"""SQLite-backed, account-scoped cache for the UFF semester catalog."""

import hashlib
import json
import sqlite3
import threading
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .uff_client import UffClient

# Keep the last good catalog indefinitely; refresh it at most weekly.
CATALOG_REFRESH_SECONDS = 7 * 24 * 60 * 60
FAILED_RETRY_SECONDS = 6 * 60 * 60
DATABASE_PATH = Path(__file__).resolve().parents[1] / "data" / "catalog.sqlite3"


def normalize_search(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def account_scope(username: str) -> str:
    """Return a stable, non-reversible account key without storing the username."""
    return hashlib.sha256(username.strip().casefold().encode("utf-8")).hexdigest()


class CatalogStore:
    def __init__(self, path: Path = DATABASE_PATH) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS catalog_items (
                    account_scope TEXT NOT NULL,
                    semester TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    professors TEXT NOT NULL,
                    seat_courses TEXT NOT NULL,
                    modality TEXT NOT NULL,
                    data TEXT NOT NULL,
                    PRIMARY KEY (account_scope, semester, item_id)
                );
                CREATE INDEX IF NOT EXISTS catalog_items_account_semester
                    ON catalog_items(account_scope, semester);
                CREATE TABLE IF NOT EXISTS catalog_sync (
                    account_scope TEXT NOT NULL,
                    semester TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at REAL,
                    completed_at REAL,
                    pages_done INTEGER NOT NULL DEFAULT 0,
                    pages_total INTEGER,
                    item_count INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    PRIMARY KEY (account_scope, semester)
                );
                """
            )
            connection.execute("UPDATE catalog_sync SET status='expired' WHERE status='running'")

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.create_function("normalize_search", 1, normalize_search, deterministic=True)
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def status(self, scope: str, semester: str) -> dict[str, Any]:
        with self._lock, self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM catalog_sync WHERE account_scope=? AND semester=?",
                (scope, semester),
            ).fetchone()
            count = connection.execute(
                "SELECT COUNT(*) FROM catalog_items WHERE account_scope=? AND semester=?",
                (scope, semester),
            ).fetchone()[0]
        if row is None:
            return {"status": "missing", "pagesDone": 0, "pagesTotal": None,
                    "itemCount": count, "stale": bool(count)}
        fresh = bool(row["completed_at"] and time.time() - row["completed_at"] < CATALOG_REFRESH_SECONDS)
        status = row["status"]
        if status == "complete" and not fresh:
            status = "expired"
        return {
            "status": status,
            "startedAt": row["started_at"],
            "pagesDone": row["pages_done"],
            "pagesTotal": row["pages_total"],
            "itemCount": count,
            "updatedAt": row["completed_at"],
            "error": row["error"],
            "stale": bool(count and not fresh),
            "fresh": fresh,
        }

    def start(self, scope: str, semester: str, pages_total: int | None) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                """INSERT INTO catalog_sync
                   (account_scope, semester, status, started_at, pages_done, pages_total, error)
                   VALUES (?, ?, 'running', ?, 0, ?, NULL)
                   ON CONFLICT(account_scope, semester) DO UPDATE SET
                     status='running', started_at=excluded.started_at,
                     pages_done=0, pages_total=excluded.pages_total, error=NULL""",
                (scope, semester, time.time(), pages_total),
            )

    def progress(self, scope: str, semester: str, pages_done: int, pages_total: int) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                "UPDATE catalog_sync SET pages_done=?, pages_total=? WHERE account_scope=? AND semester=?",
                (pages_done, pages_total, scope, semester),
            )

    def complete(self, scope: str, semester: str, items: list[dict[str, Any]]) -> None:
        with self._lock, self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM catalog_items WHERE account_scope=? AND semester=?",
                (scope, semester),
            )
            connection.executemany(
                """INSERT INTO catalog_items
                   (account_scope, semester, item_id, code, name, professors,
                    seat_courses, modality, data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        scope, semester, item["id"], item["code"], item["name"],
                        " ".join(item["professors"]), " ".join(item["seatCourses"]),
                        item["modality"], json.dumps(item, ensure_ascii=False),
                    )
                    for item in items
                ],
            )
            connection.execute(
                """UPDATE catalog_sync SET status='complete', completed_at=?,
                   pages_done=pages_total, item_count=?, error=NULL
                   WHERE account_scope=? AND semester=?""",
                (time.time(), len(items), scope, semester),
            )

    def fail(self, scope: str, semester: str, error: str) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                "UPDATE catalog_sync SET status='failed', error=? WHERE account_scope=? AND semester=?",
                (error[:500], scope, semester),
            )

    def cancel(self, scope: str) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                "UPDATE catalog_sync SET status='expired', error=NULL WHERE account_scope=? AND status='running'",
                (scope,),
            )

    def search(
        self,
        scope: str,
        semester: str,
        term: str,
        professor: str,
        page: int,
        page_size: int,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions = ["account_scope=?", "semester=?"]
        values: list[Any] = [scope, semester]
        if term.strip():
            conditions.append(
                "(instr(normalize_search(code), ?) > 0 OR instr(normalize_search(name), ?) > 0 "
                "OR instr(normalize_search(professors), ?) > 0 OR instr(normalize_search(seat_courses), ?) > 0)"
            )
            normalized_term = normalize_search(term.strip())
            values.extend([normalized_term] * 4)
        if professor.strip():
            conditions.append("instr(normalize_search(professors), ?) > 0")
            values.append(normalize_search(professor.strip()))
        where = " AND ".join(conditions)
        with self._connection() as connection:
            total = connection.execute(
                f"SELECT COUNT(*) FROM catalog_items WHERE {where}", values
            ).fetchone()[0]
            rows = connection.execute(
                f"SELECT data FROM catalog_items WHERE {where} ORDER BY code, item_id LIMIT ? OFFSET ?",
                [*values, page_size, (page - 1) * page_size],
            ).fetchall()
        return [json.loads(row["data"]) for row in rows], total


class CatalogSyncManager:
    def __init__(self, store: CatalogStore) -> None:
        self.store = store
        self._lock = threading.Lock()
        self._jobs: dict[tuple[str, str], threading.Thread] = {}
        self._cancellations: dict[tuple[str, str], threading.Event] = {}

    def ensure(self, scope: str, semester: str, client: UffClient) -> dict[str, Any]:
        status = self.store.status(scope, semester)
        if status.get("fresh") or status["status"] == "running":
            return status
        if status["status"] == "failed" and time.time() - (status.get("startedAt") or 0) < FAILED_RETRY_SECONDS:
            return status
        key = (scope, semester)
        with self._lock:
            current = self._jobs.get(key)
            if current and current.is_alive():
                return self.store.status(scope, semester)
            cancellation = threading.Event()
            self._cancellations[key] = cancellation
            job = threading.Thread(
                target=self._run,
                args=(key, client, cancellation),
                name=f"uff-catalog-{semester}",
                daemon=True,
            )
            self._jobs[key] = job
            job.start()
        return self.store.status(scope, semester)

    def cancel(self, scope: str) -> None:
        with self._lock:
            for key, cancellation in self._cancellations.items():
                if key[0] == scope:
                    cancellation.set()
        self.store.cancel(scope)

    def _run(
        self,
        key: tuple[str, str],
        client: UffClient,
        cancellation: threading.Event,
    ) -> None:
        scope, semester = key
        try:
            self.store.start(scope, semester, None)
            rows, _pages = client.fetch_catalog(
                semester,
                on_progress=lambda done, total: self.store.progress(scope, semester, done, total),
                on_start=lambda total: self.store.start(scope, semester, total),
                should_cancel=cancellation.is_set,
            )
            if cancellation.is_set():
                raise RuntimeError("Coleta cancelada.")
            self.store.complete(scope, semester, rows)
        except Exception as error:
            if not cancellation.is_set():
                self.store.fail(scope, semester, str(error))
        finally:
            with self._lock:
                self._jobs.pop(key, None)
                self._cancellations.pop(key, None)
