import inspect
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from backend.src import uff_client
from backend.src.uff_client import SessionManager, UffClient, UffError


EMPTY_SEARCH_HTML = """
<html>
  <body>
    <select id="q_anosemestre_eq"><option value="20262">2026.2</option></select>
    <footer>Atualizado em: 15/07/2026 - 12:30</footer>
  </body>
</html>
"""


class UffClientCacheTests(unittest.TestCase):
    def test_empty_curricula_is_a_cache_hit_and_fresh_forces_request(self) -> None:
        client = UffClient()
        calls = 0

        def request_json(_url: str) -> list[dict[str, object]]:
            nonlocal calls
            calls += 1
            return []

        client.request_json = request_json  # type: ignore[method-assign]

        self.assertEqual(client.fetch_curriculos("31"), [])
        self.assertEqual(client.fetch_curriculos("31"), [])
        self.assertEqual(calls, 1)

        self.assertEqual(client.fetch_curriculos("31", fresh=True), [])
        self.assertEqual(calls, 2)

    def test_expired_entry_is_only_used_when_refresh_fails(self) -> None:
        client = UffClient()
        now = [100.0]
        should_fail = False
        calls = 0

        def request_json(_url: str) -> list[dict[str, object]]:
            nonlocal calls
            calls += 1
            if should_fail:
                raise UffError("indisponivel")
            return [{"idcurriculo": 7, "identificador": "31.02.007"}]

        client.request_json = request_json  # type: ignore[method-assign]

        with patch.object(uff_client.time, "monotonic", side_effect=lambda: now[0]):
            expected = client.fetch_curriculos("31")
            now[0] += uff_client.CACHE_TTL_SECONDS + 1
            should_fail = True
            self.assertEqual(client.fetch_curriculos("31"), expected)
            self.assertEqual(calls, 2)

            now[0] += uff_client.CACHE_STALE_IF_ERROR_SECONDS + 1
            with self.assertRaisesRegex(UffError, "indisponivel"):
                client.fetch_curriculos("31")

    def test_stale_options_are_explicitly_marked_after_failed_refresh(self) -> None:
        client = UffClient()
        now = [100.0]
        should_fail = False
        calls = 0

        def request_text(_url: str, _accept: str = "text/html") -> str:
            nonlocal calls
            calls += 1
            if should_fail:
                raise UffError("indisponivel")
            return EMPTY_SEARCH_HTML

        client.request_text = request_text  # type: ignore[method-assign]

        with patch.object(uff_client.time, "monotonic", side_effect=lambda: now[0]):
            initial = client.fetch_options()
            self.assertFalse(initial["cached"])
            self.assertNotIn("stale", initial)

            now[0] += uff_client.CACHE_TTL_SECONDS + 1
            should_fail = True
            fallback = client.fetch_options()
            self.assertTrue(fallback["cached"])
            self.assertTrue(fallback["stale"])

            forced_fallback = client.fetch_options(fresh=True)
            self.assertTrue(forced_fallback["cached"])
            self.assertTrue(forced_fallback["stale"])

        self.assertEqual(calls, 3)

    def test_fresh_options_and_schedules_share_short_page_one_html_cache(self) -> None:
        client = UffClient()
        requested_urls: list[str] = []
        now = [100.0]

        def request_text(url: str, _accept: str = "text/html") -> str:
            requested_urls.append(url)
            return EMPTY_SEARCH_HTML

        client.request_text = request_text  # type: ignore[method-assign]

        with patch.object(uff_client.time, "monotonic", side_effect=lambda: now[0]):
            options = client.fetch_options(fresh=True)
            schedules = client.fetch_schedules(fresh=True)
            cached_schedules = client.fetch_schedules()

            self.assertFalse(options["cached"])
            self.assertFalse(schedules["cached"])
            self.assertTrue(cached_schedules["cached"])
            self.assertEqual(schedules["items"], [])
            self.assertEqual(len(requested_urls), 1)

            client.fetch_schedules(fresh=True)
            self.assertEqual(len(requested_urls), 1)

            now[0] += uff_client.HTML_CACHE_TTL_SECONDS + 1
            client.fetch_schedules(fresh=True)
            self.assertEqual(len(requested_urls), 2)

    def test_schedules_reports_truncation_at_page_limit(self) -> None:
        client = UffClient()
        requested_urls: list[str] = []

        def request_text(url: str, _accept: str = "text/html") -> str:
            requested_urls.append(url)
            return '<div class="pagination"><a rel="next" href="?page=99">Próxima</a></div>'

        client.request_text = request_text  # type: ignore[method-assign]

        with patch.object(uff_client, "MAX_PAGES", 2):
            result = client.fetch_schedules(fresh=True)
            refreshed = client.fetch_schedules(fresh=True)

        self.assertEqual(result["pagesFetched"], 2)
        self.assertTrue(result["truncated"])
        self.assertEqual(refreshed["pagesFetched"], 2)
        self.assertTrue(refreshed["truncated"])
        self.assertEqual(len(requested_urls), 3)
        self.assertEqual(sum("page=2" in url for url in requested_urls), 2)

    def test_cache_is_bounded_lru(self) -> None:
        with patch.object(uff_client, "CACHE_MAX_ENTRIES", 3):
            client = UffClient()
        client.request_json = lambda _url: []  # type: ignore[method-assign]

        for course_id in range(4):
            client.fetch_curriculos(str(course_id))

        self.assertEqual(len(client.cache), 3)
        self.assertNotIn("curriculos:0", client.cache)

    def test_concurrent_misses_use_one_loader(self) -> None:
        client = UffClient()
        loader_started = threading.Event()
        release_loader = threading.Event()
        calls = 0

        def request_json(_url: str) -> list[dict[str, object]]:
            nonlocal calls
            calls += 1
            loader_started.set()
            self.assertTrue(release_loader.wait(2))
            return []

        client.request_json = request_json  # type: ignore[method-assign]

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(client.fetch_curriculos, "31")
            self.assertTrue(loader_started.wait(2))
            second = executor.submit(client.fetch_curriculos, "31")

            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                with client._cache_lock:
                    slot = client._key_slots.get("curriculos:31")
                    if slot and slot.users == 2:
                        break
                time.sleep(0.001)
            else:
                self.fail("segunda chamada não aguardou o single-flight")

            release_loader.set()
            self.assertEqual(first.result(timeout=2), [])
            self.assertEqual(second.result(timeout=2), [])

        self.assertEqual(calls, 1)


class UffClientIoTests(unittest.TestCase):
    def test_text_and_json_requests_share_one_session_io_lock(self) -> None:
        class FakeResponse:
            status_code = 200
            text = EMPTY_SEARCH_HTML

            @staticmethod
            def json() -> list[object]:
                return []

        class CoordinatedSession:
            def __init__(self) -> None:
                self.guard = threading.Lock()
                self.first_entered = threading.Event()
                self.overlap = threading.Event()
                self.release = threading.Event()
                self.active = 0
                self.max_active = 0
                self.calls = 0

            def get(self, _url: str, **_kwargs: object) -> FakeResponse:
                with self.guard:
                    self.calls += 1
                    self.active += 1
                    self.max_active = max(self.max_active, self.active)
                    if self.active > 1:
                        self.overlap.set()
                    self.first_entered.set()
                if not self.release.wait(2):
                    raise AssertionError("request de teste não foi liberado")
                with self.guard:
                    self.active -= 1
                return FakeResponse()

        session = CoordinatedSession()
        client = UffClient(session=session)  # type: ignore[arg-type]
        start = threading.Barrier(3)
        text_attempting = threading.Event()
        json_attempting = threading.Event()

        def fetch_text() -> str:
            start.wait()
            text_attempting.set()
            return client.request_text("https://example.test/text")

        def fetch_json() -> object:
            start.wait()
            json_attempting.set()
            return client.request_json("https://example.test/json")

        with ThreadPoolExecutor(max_workers=2) as executor:
            text_future = executor.submit(fetch_text)
            json_future = executor.submit(fetch_json)
            start.wait()
            self.assertTrue(text_attempting.wait(2))
            self.assertTrue(json_attempting.wait(2))
            self.assertTrue(session.first_entered.wait(2))
            self.assertFalse(session.overlap.wait(0.05))
            session.release.set()
            self.assertEqual(text_future.result(timeout=2), EMPTY_SEARCH_HTML)
            self.assertEqual(json_future.result(timeout=2), [])

        self.assertEqual(session.calls, 2)
        self.assertEqual(session.max_active, 1)


class SessionManagerTests(unittest.TestCase):
    def test_session_contract_is_manual_only(self) -> None:
        manager = SessionManager()

        self.assertEqual(
            set(manager.status()),
            {"authenticated", "username", "lastLoginAt", "expiresAt", "lastError"},
        )
        self.assertFalse(hasattr(uff_client, "env_credentials"))
        self.assertFalse(hasattr(uff_client, "env_bool"))
        self.assertFalse(hasattr(manager, "ensure_login"))
        self.assertEqual(
            list(inspect.signature(manager.login).parameters),
            ["username", "password", "remember"],
        )

    def test_session_state_operations_are_reentrant_and_expire_atomically(self) -> None:
        manager = SessionManager()
        authenticated_client = UffClient()
        public_client = UffClient()
        login_monotonic = time.monotonic()

        with manager._lock:
            manager._client = authenticated_client
            manager._username = "12345678900"
            manager._last_login_at = 1_000.0
            manager._last_login_monotonic = login_monotonic
            self.assertTrue(manager.status()["authenticated"])
            self.assertIs(manager.current_client(public_client), authenticated_client)

        with patch.object(
            uff_client.time,
            "monotonic",
            return_value=login_monotonic + uff_client.SESSION_TTL_SECONDS + 1,
        ):
            status = manager.status()

        self.assertFalse(status["authenticated"])
        self.assertIsNone(status["username"])
        self.assertIsNone(status["lastLoginAt"])
        self.assertIsNone(status["expiresAt"])
        self.assertIs(manager.current_client(public_client), public_client)


if __name__ == "__main__":
    unittest.main()
