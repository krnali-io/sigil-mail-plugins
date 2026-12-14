import unittest
from unittest.mock import patch, MagicMock
import httpx
from sigil_mail import keys


class TestKeys(unittest.TestCase):
    def test_isolation(self):
        for provider, url in keys.PROVIDERS.items():
            value = "synthetic-" + provider
            store = MagicMock()

            def check(r):
                self.assertEqual(str(r.url), url)
                self.assertEqual(r.method, "GET")
                self.assertEqual(
                    r.headers.get("x-api-key") or r.headers.get("authorization"),
                    value if provider == "claude" else "Bearer " + value,
                )
                self.assertFalse(r.content)
                return httpx.Response(
                    200, json={"data": {} if provider == "openrouter" else []}
                )

            keys.verify_save(provider, value, store, httpx.MockTransport(check))
            store.set_password.assert_called_once_with(keys.SERVICE, provider, value)
            with patch.object(keys, "vault", return_value=store):
                store.get_password.return_value = value
                self.assertEqual(keys.resolve(provider), value)
                store.get_password.assert_called_with(keys.SERVICE, provider)

    def test_errors_do_not_replace_key(self):
        store = MagicMock()
        for code in (301, 401, 403, 429, 500):
            with self.assertRaises(httpx.HTTPStatusError):
                keys.verify_save(
                    "claude",
                    "synthetic-only",
                    store,
                    httpx.MockTransport(
                        lambda r: httpx.Response(
                            code, headers={"Location": "https://other.invalid"}
                        )
                    ),
                )
        store.set_password.assert_not_called()

    def test_reject_custom_destination(self):
        with self.assertRaises(ValueError):
            keys.headers("https://example.org", "sample-key")
