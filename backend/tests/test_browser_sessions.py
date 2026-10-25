import unittest
from concurrent.futures import ThreadPoolExecutor

from backend.src.main import BrowserSessionStore


class FakeSessionManager:
    def __init__(self, expired: bool = False) -> None:
        self.is_expired = expired
        self.cleared = False

    def expired(self) -> bool:
        return self.is_expired

    def clear(self) -> None:
        self.cleared = True


class BrowserSessionStoreTests(unittest.TestCase):
    def test_keeps_each_browser_session_isolated(self) -> None:
        store = BrowserSessionStore()
        first = FakeSessionManager()
        second = FakeSessionManager()

        first_token = store.put(first)  # type: ignore[arg-type]
        second_token = store.put(second)  # type: ignore[arg-type]

        self.assertNotEqual(first_token, second_token)
        self.assertIs(store.get(first_token), first)
        self.assertIs(store.get(second_token), second)

    def test_replaces_and_clears_previous_session(self) -> None:
        store = BrowserSessionStore()
        previous = FakeSessionManager()
        replacement = FakeSessionManager()
        previous_token = store.put(previous)  # type: ignore[arg-type]

        replacement_token = store.put(  # type: ignore[arg-type]
            replacement, previous_token=previous_token
        )

        self.assertEqual(replacement_token, previous_token)
        self.assertTrue(previous.cleared)
        self.assertIs(store.get(replacement_token), replacement)

    def test_removes_expired_sessions(self) -> None:
        store = BrowserSessionStore()
        expired = FakeSessionManager(expired=True)
        token = store.put(expired)  # type: ignore[arg-type]

        self.assertIsNone(store.get(token))
        self.assertTrue(expired.cleared)

    def test_simultaneous_replacements_keep_one_browser_token(self) -> None:
        store = BrowserSessionStore()
        original = FakeSessionManager()
        token = store.put(original)  # type: ignore[arg-type]
        replacements = [FakeSessionManager(), FakeSessionManager()]

        with ThreadPoolExecutor(max_workers=2) as executor:
            tokens = list(
                executor.map(
                    lambda manager: store.put(  # type: ignore[arg-type]
                        manager, previous_token=token
                    ),
                    replacements,
                )
            )

        self.assertEqual(tokens, [token, token])
        self.assertIn(store.get(token), replacements)
        self.assertTrue(original.cleared)
        self.assertEqual(sum(manager.cleared for manager in replacements), 1)


if __name__ == "__main__":
    unittest.main()
