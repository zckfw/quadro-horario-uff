import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.src import main
from backend.src.uff_client import UffError


class FakeSchedulesClient:
    def fetch_schedules(self, _params: object, fresh: bool = False) -> dict[str, object]:
        return {"items": [], "cached": False, "fresh": fresh}


class FakeSessionManager:
    def __init__(self) -> None:
        self.username: str | None = None
        self.client = FakeSchedulesClient()
        self.is_expired = False

    def expired(self) -> bool:
        return self.is_expired

    def login(self, username: str, password: str, remember: bool = False) -> dict[str, object]:
        if password == "invalid":
            raise UffError("Login recusado pela UFF.")
        self.username = username
        return self.status()

    def status(self) -> dict[str, object]:
        return {
            "authenticated": self.username is not None,
            "username": self.username,
            "lastLoginAt": None,
            "expiresAt": None,
            "lastError": None,
        }

    def current_client(self, public_client: object) -> object:
        return self.client if self.username is not None else public_client

    def clear(self) -> None:
        self.username = None


class SessionApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_store = main.browser_sessions
        self.original_public_client = main.public_client
        main.browser_sessions = main.BrowserSessionStore()
        main.public_client = FakeSchedulesClient()  # type: ignore[assignment]
        self.session_manager_patch = patch.object(main, "SessionManager", FakeSessionManager)
        self.session_manager_patch.start()

    def tearDown(self) -> None:
        self.session_manager_patch.stop()
        main.browser_sessions = self.original_store
        main.public_client = self.original_public_client

    def test_isolates_two_browsers_and_sets_an_opaque_secure_cookie(self) -> None:
        first = TestClient(main.app, base_url="https://testserver")
        second = TestClient(main.app, base_url="https://testserver")

        first_login = first.post(
            "/api/session/login",
            json={"username": "11111111111", "password": "first-secret", "remember": True},
        )
        second_login = second.post(
            "/api/session/login",
            json={"username": "22222222222", "password": "second-secret"},
        )

        self.assertEqual(first_login.status_code, 200)
        self.assertEqual(second_login.status_code, 200)
        first_cookie = first.cookies.get(main.SESSION_COOKIE)
        second_cookie = second.cookies.get(main.SESSION_COOKIE)
        self.assertTrue(first_cookie)
        self.assertTrue(second_cookie)
        self.assertNotEqual(first_cookie, second_cookie)

        set_cookie = first_login.headers["set-cookie"]
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("Secure", set_cookie)
        self.assertIn("SameSite=lax", set_cookie)
        self.assertIn("Max-Age=1200", set_cookie)
        self.assertNotIn("first-secret", set_cookie)
        self.assertNotIn("11111111111", set_cookie)

        self.assertEqual(first.get("/api/session").json()["username"], "11111111111")
        self.assertEqual(second.get("/api/session").json()["username"], "22222222222")
        self.assertTrue(first.get("/api/schedules").json()["authenticated"])
        anonymous = TestClient(main.app, base_url="https://testserver")
        self.assertFalse(anonymous.get("/api/schedules").json()["authenticated"])

        first_manager = main.browser_sessions.get(first_cookie)
        self.assertIsNotNone(first_manager)
        first_manager.is_expired = True  # type: ignore[attr-defined]
        self.assertFalse(first.get("/api/schedules").json()["authenticated"])
        self.assertTrue(second.get("/api/schedules").json()["authenticated"])

        first.post("/api/session/logout")
        self.assertFalse(first.get("/api/session").json()["authenticated"])
        self.assertTrue(second.get("/api/session").json()["authenticated"])

    def test_failed_relogin_preserves_the_existing_browser_session(self) -> None:
        client = TestClient(main.app, base_url="https://testserver")
        client.post(
            "/api/session/login",
            json={"username": "11111111111", "password": "valid"},
        )
        previous_cookie = client.cookies.get(main.SESSION_COOKIE)

        failed = client.post(
            "/api/session/login",
            json={"username": "22222222222", "password": "invalid"},
        )

        self.assertEqual(failed.status_code, 400)
        self.assertEqual(client.cookies.get(main.SESSION_COOKIE), previous_cookie)
        self.assertEqual(client.get("/api/session").json()["username"], "11111111111")


if __name__ == "__main__":
    unittest.main()
