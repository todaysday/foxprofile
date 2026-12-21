import unittest
from unittest.mock import AsyncMock

from camoucat.ip import proxy_auth_init_script

from src.services.browser.runner import _configure_persistent_proxy


class PersistentProxyTest(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_socks5(self):
        context = AsyncMock()
        proxy = dict(server="socks5://127.0.0.1:8888", username="demo", password="fixture")
        await _configure_persistent_proxy(context, proxy)
        auth = dict(host="127.0.0.1", port=8888, username="demo", password="fixture")
        context.add_init_script.assert_awaited_once_with(script=proxy_auth_init_script(auth))

    async def test_driver_error_hides_credentials(self):
        context = AsyncMock()
        context.add_init_script.side_effect = RuntimeError("secret-fixture")
        proxy = dict(server="socks5://127.0.0.1:8888", username="demo", password="secret-fixture")
        with self.assertRaisesRegex(RuntimeError, "^Could not configure SOCKS5 authentication$"):
            await _configure_persistent_proxy(context, proxy)

    async def test_other_connections_are_unchanged(self):
        context = AsyncMock()
        for proxy in (
            None,
            {"server": "socks5://host:8000"},
            {"server": "http://host:8000", "username": "demo", "password": "fixture"},
        ):
            await _configure_persistent_proxy(context, proxy)
        context.add_init_script.assert_not_called()


if __name__ == "__main__":
    unittest.main()
