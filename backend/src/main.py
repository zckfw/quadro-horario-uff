import logging
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .catalog import CatalogStore, CatalogSyncManager

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_DIR = ROOT / "public"

from .uff_client import DEFAULT_FILTERS, SESSION_TTL_SECONDS, SessionManager, UffClient, UffError

app = FastAPI(title="Quadro UFF")
public_client = UffClient()
SESSION_COOKIE = "quadro_uff_session"
logger = logging.getLogger(__name__)


class BrowserSessionStore:
    """Keeps UFF cookies server-side and isolates them by browser."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._sessions: dict[str, SessionManager] = {}

    def _pop_expired_locked(self) -> list[SessionManager]:
        expired_tokens = [
            token for token, manager in self._sessions.items() if manager.expired()
        ]
        return [self._sessions.pop(token) for token in expired_tokens]

    @staticmethod
    def _clear(managers: list[SessionManager]) -> None:
        for manager in managers:
            manager.clear()

    def get(self, token: str | None) -> SessionManager | None:
        if not token:
            return None
        with self._lock:
            expired = self._pop_expired_locked()
            manager = self._sessions.get(token)
        self._clear(expired)
        return manager

    def put(self, manager: SessionManager, previous_token: str | None = None) -> str:
        with self._lock:
            expired = self._pop_expired_locked()
            # Reuse only a token that this process actually issued. Besides avoiding
            # orphan sessions on simultaneous logins, this rejects cookie fixation
            # with an arbitrary client-provided value.
            token = (
                previous_token
                if previous_token and previous_token in self._sessions
                else token_urlsafe(32)
            )
            previous = self._sessions.get(token)
            self._sessions[token] = manager
        to_clear = expired + ([previous] if previous and previous is not manager else [])
        self._clear(to_clear)
        return token

    def pop(self, token: str | None) -> SessionManager | None:
        if not token:
            return None
        with self._lock:
            return self._sessions.pop(token, None)

    def has_other_account_session(self, username: str, excluded_token: str | None) -> bool:
        with self._lock:
            return any(
                token != excluded_token
                and (status := manager.status()).get("authenticated")
                and (status.get("username") or "").casefold() == username.casefold()
                for token, manager in self._sessions.items()
            )


browser_sessions = BrowserSessionStore()
catalog_store = CatalogStore()
catalog_sync = CatalogSyncManager(catalog_store)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LoginRequest(BaseModel):
    username: str
    password: str
    remember: bool = False


@app.exception_handler(UffError)
async def uff_error_handler(_request: Request, exc: UffError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"error": str(exc)})


def query_dict(request: Request) -> dict[str, Any]:
    return dict(request.query_params.multi_items())


def session_token(request: Request) -> str | None:
    return request.cookies.get(SESSION_COOKIE)


def active_session(request: Request) -> SessionManager | None:
    return browser_sessions.get(session_token(request))


def require_authenticated_session(request: Request) -> tuple[SessionManager, str]:
    manager = active_session(request)
    if not manager:
        raise HTTPException(status_code=401, detail="Entre na sua conta UFF para continuar.")
    status = manager.status()
    if not status["authenticated"] or not status["username"]:
        raise HTTPException(status_code=401, detail="Sua sessão UFF expirou. Entre novamente.")
    return manager, account_scope(status["username"])


def active_client(request: Request) -> UffClient:
    manager = active_session(request)
    return manager.current_client(public_client) if manager else public_client


def public_session_status() -> dict[str, Any]:
    return SessionManager().status()


@app.get("/api/health")
def health() -> dict[str, bool]:
    return {"ok": True}


@app.get("/api/defaults")
def defaults() -> dict[str, str]:
    return DEFAULT_FILTERS


@app.get("/api/session")
def session_status(request: Request, response: Response) -> dict[str, Any]:
    token = session_token(request)
    manager = browser_sessions.get(token)
    if token and not manager:
        response.delete_cookie(SESSION_COOKIE, path="/", samesite="lax")
    return manager.status() if manager else public_session_status()


@app.post("/api/session/login")
def login(payload: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    manager = SessionManager()
    status = manager.login(payload.username, payload.password, payload.remember)
    token = browser_sessions.put(manager, session_token(request))
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_TTL_SECONDS if payload.remember else None,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )
    return status


@app.post("/api/session/logout")
def logout(request: Request, response: Response) -> dict[str, Any]:
    token = session_token(request)
    manager = browser_sessions.get(token)
    if manager:
        username = manager.status().get("username")
        if username and not browser_sessions.has_other_account_session(username, token):
            catalog_sync.cancel(account_scope(username))
    manager = browser_sessions.pop(token)
    if manager:
        manager.clear()
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="lax")
    return public_session_status()


@app.get("/api/options")
def options(request: Request) -> dict[str, Any]:
    params = query_dict(request)
    return public_client.fetch_options(params, fresh=params.get("fresh") == "1")


@app.get("/api/curriculos")
def curriculos(request: Request) -> list[dict[str, Any]]:
    params = query_dict(request)
    idcurso = params.get("idcurso") or params.get("curso") or DEFAULT_FILTERS["curso"]
    return public_client.fetch_curriculos(
        str(idcurso), fresh=params.get("fresh") == "1"
    )


@app.get("/api/schedules")
def schedules(request: Request) -> dict[str, Any]:
    params = query_dict(request)
    scope = "public-ciencia-da-computacao"
    client = public_client
    filters = {**DEFAULT_FILTERS, **params}
    filters["curso"] = "31"
    semester = str(filters.get("anoSemestre") or DEFAULT_FILTERS["anoSemestre"])
    try:
        page = max(1, int(params.get("page", "1")))
        page_size = min(100, max(1, int(params.get("pageSize", "15"))))
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Página inválida.") from error
    sync = catalog_sync.ensure(scope, semester, client)
    items, count = catalog_store.search(
        scope,
        semester,
        str(filters.get("termo") or ""),
        str(filters.get("professor") or ""),
        page,
        page_size,
    )
    total_pages = (count + page_size - 1) // page_size
    return {
        "defaults": DEFAULT_FILTERS,
        "filters": filters,
        "sourceUrl": "sqlite://catalog",
        "updatedAt": sync.get("updatedAt"),
        "pagesFetched": sync.get("pagesDone", 0),
        "pages": [],
        "truncated": False,
        "count": count,
        "page": page,
        "pageSize": page_size,
        "totalPages": total_pages,
        "items": items,
        "cached": sync.get("fresh", False),
        "stale": sync.get("stale", False),
        "authenticated": bool(active_session(request) and active_session(request).status()["authenticated"]),
        "syncing": sync["status"] in {"missing", "expired", "running"},
        "sync": sync,
    }


@app.get("/api/catalog/status")
def catalog_status(request: Request, anoSemestre: str = DEFAULT_FILTERS["anoSemestre"]) -> dict[str, Any]:
    return catalog_store.status("public-ciencia-da-computacao", anoSemestre)


@app.post("/api/catalog/warm")
def warm_catalog(anoSemestre: str = DEFAULT_FILTERS["anoSemestre"]) -> dict[str, Any]:
    """Warm or refresh the shared course catalog without blocking the browser."""
    return catalog_sync.ensure("public-ciencia-da-computacao", anoSemestre, public_client)


@app.exception_handler(Exception)
async def generic_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})
    logger.error(
        "Unhandled API error",
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(status_code=500, content={"error": "Erro interno inesperado."})


app.mount("/", StaticFiles(directory=PUBLIC_DIR, html=True), name="public")
