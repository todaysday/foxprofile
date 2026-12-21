"""Remote control of a running profile's pages.

runner.py starts `serve()` next to the browser. It listens on 127.0.0.1 on a
random port, requires a random per-launch token, and announces itself on
stdout as "CONTROL:<port>:<token>" so the launcher can forward API calls.
"""

from __future__ import annotations

import asyncio
import base64
import math
import os
import re
import secrets
from typing import Any
from urllib.parse import unquote, urlparse

from aiohttp import web

ALLOWED_SCHEMES = ("http", "https", "about")
MAX_FULL_PAGE_HEIGHT = 16_384
MAX_TEXT = 40_000
TOKEN_HEADER = "X-Control-Token"


class ControlError(Exception):
    pass


_SCHEME = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*):(.*)$", re.S)


def _check_url(url: str) -> str:
    url = url.strip()
    # "%66ile:" or "java%73cript:" would miss _SCHEME and get https:// prepended;
    # decode a percent-encoded scheme and check it like any other.
    colon = url.find(":")
    slash = url.find("/")
    if colon != -1 and "%" in url[:colon] and (slash == -1 or colon < slash):
        decoded_scheme = unquote(url[:colon]).lower()
        if decoded_scheme not in ALLOWED_SCHEMES:
            raise ControlError(f"URL scheme '{decoded_scheme}' is not allowed")

    match = _SCHEME.match(url)
    # "localhost:8080/x" looks like a scheme but is host:port; bare hosts get https.
    if not match or re.match(r"\d+(/|$)", match.group(2)):
        url = "https://" + url
    try:
        parsed = urlparse(url)
        host = parsed.hostname
    except ValueError as e:  # e.g. an unclosed IPv6 bracket: "[::1"
        raise ControlError(f"Malformed URL: {e}") from e
    scheme = parsed.scheme.lower()
    if scheme in ("http", "https") and not host:
        # Older Python versions parse "https://[]" without raising.
        raise ControlError("Malformed URL: no host")
    if scheme not in ALLOWED_SCHEMES:
        # file:, view-source:, chrome: etc. would let a remote caller read
        # local files or browser internals through the snapshot.
        raise ControlError(f"URL scheme '{scheme}' is not allowed")
    if scheme == "about" and url.lower() != "about:blank":
        # about:config, about:logins etc. expose or change browser internals.
        raise ControlError("Only about:blank is allowed among about: pages")
    return url


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


async def _read_private_clipboard(display: str) -> str:
    """Never use the server desktop or a display supplied by an API client."""
    if not re.fullmatch(r":\d+", display) or not os.environ.get("XAUTHORITY"):
        raise ControlError("Private clipboard unavailable")
    try:
        process = await asyncio.create_subprocess_exec(
            "/usr/bin/xclip",
            "-display",
            display,
            "-selection",
            "clipboard",
            "-target",
            "UTF8_STRING",
            "-out",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(3):
                try:
                    await process.stdout.readexactly(4 * MAX_TEXT + 1)
                except asyncio.IncompleteReadError as end:
                    if await process.wait():
                        return ""
                    return end.partial.decode("utf-8")
                raise ControlError("Clipboard text exceeds the limit")
        finally:
            if process.returncode is None:
                process.kill()
                await process.communicate()
    except (OSError, TimeoutError, UnicodeError):
        raise ControlError("Could not read the profile clipboard") from None


class PageController:
    """Executes control actions against a Playwright BrowserContext."""

    def __init__(self, context: Any, *, private_display: str | None = None) -> None:
        self._private_display = private_display
        self._context = context
        self._current: Any = None
        self._menu: tuple[str, Any, Any, list] | None = None

    # --- page selection ---------------------------------------------------

    def _open_pages(self) -> list[Any]:
        return [p for p in self._context.pages if not p.is_closed()]

    async def _page(self) -> Any:
        pages = self._open_pages()
        if self._current is not None and not self._current.is_closed():
            return self._current
        if pages:
            self._current = pages[-1]
            return self._current
        self._current = await self._context.new_page()
        return self._current

    async def _describe(self, page: Any) -> dict[str, Any]:
        return {"url": page.url, "title": await page.title()}

    # --- actions ----------------------------------------------------------

    async def navigate(self, url: str, wait_until: str = "load") -> dict[str, Any]:
        page = await self._page()
        await page.goto(_check_url(url), wait_until=wait_until)
        return await self._describe(page)

    async def back(self) -> dict[str, Any]:
        page = await self._page()
        await page.go_back()
        return await self._describe(page)

    async def snapshot(self, max_chars: int = MAX_TEXT) -> dict[str, Any]:
        """Accessibility tree of the page: roles, names and text, compact."""
        page = await self._page()
        aria = await page.locator("body").aria_snapshot()
        aria, truncated = _truncate(aria, max_chars)
        return {**await self._describe(page), "snapshot": aria, "truncated": truncated}

    async def text(self, selector: str = "body", max_chars: int = MAX_TEXT) -> dict[str, Any]:
        page = await self._page()
        content = await page.locator(selector).first.inner_text()
        content, truncated = _truncate(content, max_chars)
        return {"text": content, "truncated": truncated}

    async def click(self, selector: str, timeout: int = 10_000) -> dict[str, Any]:
        page = await self._page()
        await page.locator(selector).first.click(timeout=timeout)
        return await self._describe(page)

    async def type(
        self,
        selector: str,
        text: str,
        submit: bool = False,
        clear: bool = True,
        timeout: int = 10_000,
    ) -> dict[str, Any]:
        page = await self._page()
        field = page.locator(selector).first
        if clear:
            await field.fill("", timeout=timeout)
        # Camoufox's Myuri wrapper owns the per-key timing; do not override delay.
        await field.press_sequentially(text, timeout=timeout)
        if submit:
            await field.press("Enter")
        return await self._describe(page)

    async def press(self, key: str, selector: str | None = None) -> dict[str, Any]:
        page = await self._page()
        if selector:
            await page.locator(selector).first.press(key)
        else:
            await page.keyboard.press(key)
        return await self._describe(page)

    async def click_at(
        self, x: float, y: float, viewer: bool = False,
        menu_id: str | None = None, option_index: int | None = None,
        include_frame: bool = False,
    ) -> dict[str, Any]:
        page = await self._page()
        if menu_id is not None or option_index is not None:
            await self._choose_option(page, menu_id, option_index)
        elif viewer and (menu := await self._viewer_menu(page, x, y)):
            return {**await self._describe(page), "menu": menu}
        else:
            await page.mouse.click(x, y)
        if include_frame:
            # The click has already succeeded. A navigation can interrupt capture.
            from playwright.async_api import Error as PlaywrightError

            try:
                return await self.screenshot(viewer=True)
            except PlaywrightError:
                return {"frame_pending": True}
        return await self._describe(page)

    async def gesture(
        self,
        kind: str,
        x: float,
        y: float,
        delta_x: float | None = None,
        delta_y: float | None = None,
        end_x: float | None = None,
        end_y: float | None = None,
    ) -> dict[str, Any]:
        values = (x, y, delta_x, delta_y, end_x, end_y)
        if any(value is not None and not math.isfinite(value) for value in values):
            raise ControlError("Gesture coordinates and deltas must be finite")
        if x < 0 or y < 0:
            raise ControlError("Gesture coordinates must be nonnegative")
        page = await self._page()
        if kind == "wheel" and delta_x is not None and delta_y is not None:
            if abs(delta_x) > 10_000 or abs(delta_y) > 10_000:
                raise ControlError("Wheel deltas must be between -10000 and 10000")
            await page.mouse.move(x, y)
            await page.mouse.wheel(delta_x, delta_y)
        elif kind == "drag" and end_x is not None and end_y is not None:
            if end_x < 0 or end_y < 0:
                raise ControlError("Gesture coordinates must be nonnegative")
            await page.mouse.move(x, y)
            await page.mouse.down()
            try:
                for step in range(1, 11):
                    ratio = step / 10
                    await page.mouse.move(x + (end_x - x) * ratio, y + (end_y - y) * ratio)
            finally:
                await page.mouse.up()
        else:
            raise ControlError("Invalid gesture parameters")
        return await self._describe(page)

    # Browser-native popups are outside the page screenshot. Keep the actual
    # element on the server so a delayed choice cannot click a different field.
    _OPTIONS = """s => Array.from(s.options, o => ({
        label: o.label, disabled: o.matches(':disabled') || o.hidden, value: o.value
    }))"""

    async def _viewer_menu(self, page: Any, x: float, y: float) -> dict | None:
        if self._menu:
            previous = self._menu
            self._menu = None
            await previous[2].dispose()
        handle = await page.evaluate_handle("""([x, y]) => {
            const s = document.elementFromPoint(x, y);
            return s instanceof HTMLSelectElement && !s.multiple && s.size <= 1
                && !s.matches(':disabled') && s.options.length ? s : null;
        }""", [x, y])
        field = handle.as_element()
        if field is None:
            await handle.dispose()
            return None
        options = await field.evaluate(self._OPTIONS)
        selected = await field.evaluate("s => s.selectedIndex")
        key = secrets.token_hex(16)
        self._menu = (key, page, field, options)
        return {
            "id": key, "selected": selected,
            "options": [{"label": o["label"], "disabled": o["disabled"]} for o in options],
        }

    async def _choose_option(self, page: Any, key: str | None, index: int | None) -> None:
        menu = self._menu
        if not menu or menu[0] != key or menu[1] is not page:
            raise ControlError("Dropdown expired. Open it again.")
        self._menu = None
        _, _, field, options = menu
        try:
            if (
                index is None or not 0 <= index < len(options) or options[index]["disabled"]
                or not await field.evaluate(
                    "s => s.isConnected && !s.multiple && s.size <= 1 && !s.matches(':disabled')"
                )
                or await field.evaluate(self._OPTIONS) != options
            ):
                raise ControlError("Dropdown changed. Open it again.")
            await field.select_option(index=index, timeout=2000)
        finally:
            await field.dispose()

    async def clipboard(self, selection: bool = False) -> dict[str, str]:
        """Read an explicit selection or this run's private X11 clipboard."""
        if selection or not self._private_display:
            page = await self._page()
            frame = page.main_frame
            while frame.child_frames:
                active = await frame.evaluate_handle("document.activeElement")
                try:
                    element = active.as_element()
                    focused = await element.content_frame() if element else None
                finally:
                    await active.dispose()
                if not focused:
                    break
                frame = focused
            text = await frame.evaluate(
                """limit => {
                const el = document.activeElement;
                if (el?.type === 'password') return '';
                const value = typeof el?.selectionStart === 'number'
                    ? el.value.slice(el.selectionStart, el.selectionEnd)
                    : window.getSelection()?.toString() || '';
                return value.slice(0, limit + 1);
            }""",
                MAX_TEXT,
            )
        else:
            text = await _read_private_clipboard(self._private_display)
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            raise ControlError("Clipboard text exceeds the limit")
        return {"text": text}

    async def keyboard_type(self, text: str) -> dict[str, Any]:
        """Type into whatever element has focus."""
        page = await self._page()
        await page.keyboard.type(text)
        return await self._describe(page)

    async def wait_for(self, selector: str, timeout: int = 15_000) -> dict[str, Any]:
        page = await self._page()
        await page.locator(selector).first.wait_for(timeout=timeout)
        return await self._describe(page)

    async def screenshot(self, full_page: bool = False, viewer: bool = False) -> dict[str, Any]:
        page = await self._page()
        if full_page:
            height = await page.evaluate("() => document.documentElement.scrollHeight")
            if height > MAX_FULL_PAGE_HEIGHT:
                raise ControlError(
                    f"Page is {height}px tall; full-page screenshots are limited to "
                    f"{MAX_FULL_PAGE_HEIGHT}px. Scroll and take viewport screenshots instead.",
                )
        if viewer:
            png = await page.screenshot(type="png", scale="css", timeout=1800)
            return {"png_base64": base64.b64encode(png).decode()}
        png = await page.screenshot(full_page=full_page, type="png", scale="css")
        return {**await self._describe(page), "png_base64": base64.b64encode(png).decode()}

    async def evaluate(self, script: str) -> dict[str, Any]:
        page = await self._page()
        return {"result": await page.evaluate(script)}

    async def tabs(self) -> dict[str, Any]:
        current = await self._page()
        pages = self._open_pages()
        return {
            "tabs": [
                {"index": i, "url": p.url, "title": await p.title(), "active": p is current}
                for i, p in enumerate(pages)
            ],
        }

    async def tab_new(self, url: str | None = None) -> dict[str, Any]:
        self._current = await self._context.new_page()
        if url:
            await self._current.goto(_check_url(url))
        return await self.tabs()

    async def tab_select(self, index: int) -> dict[str, Any]:
        pages = self._open_pages()
        if not 0 <= index < len(pages):
            raise ControlError(f"No tab at index {index}")
        self._current = pages[index]
        await self._current.bring_to_front()
        return await self.tabs()

    async def tab_close(self, index: int) -> dict[str, Any]:
        pages = self._open_pages()
        if not 0 <= index < len(pages):
            raise ControlError(f"No tab at index {index}")
        if len(pages) == 1:
            # Closing the last tab closes the profile's browser.
            raise ControlError("Cannot close the last tab; stop the profile instead")
        await pages[index].close()
        self._current = None
        return await self.tabs()

    ACTIONS = (
        "navigate",
        "back",
        "snapshot",
        "text",
        "click",
        "type",
        "press",
        "click_at",
        "gesture",
        "clipboard",
        "keyboard_type",
        "wait_for",
        "screenshot",
        "evaluate",
        "tabs",
        "tab_new",
        "tab_select",
        "tab_close",
    )

    async def dispatch(self, action: str, params: dict[str, Any]) -> Any:
        if action not in self.ACTIONS:
            raise ControlError(f"Unknown action '{action}'")
        try:
            return await getattr(self, action)(**params)
        except TypeError as e:
            raise ControlError(f"Invalid parameters for '{action}': {e}") from e


def build_app(controller: PageController, token: str) -> web.Application:
    async def handle(request: web.Request) -> web.Response:
        if not secrets.compare_digest(request.headers.get(TOKEN_HEADER, ""), token):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        try:
            body = await request.json()
            result = await controller.dispatch(body.get("action", ""), body.get("params") or {})
        except ControlError as e:
            return web.json_response({"ok": False, "error": str(e)}, status=400)
        except Exception as e:  # Playwright timeouts, navigation errors, JS errors
            message = " ".join(str(e).split())
            if "Call log:" in message:
                message = message.split("Call log:", 1)[0].strip()
            return web.json_response(
                {"ok": False, "error": f"{type(e).__name__}: {message[:500]}"},
                status=422,
            )
        return web.json_response({"ok": True, "result": result})

    app = web.Application(client_max_size=4 * 1024 * 1024)
    app.router.add_post("/action", handle)
    return app


async def serve(
    context: Any, *, private_display: str | None = None
) -> tuple[web.AppRunner, int, str]:
    """Start the control server for a context. Returns (runner, port, token)."""
    token = secrets.token_urlsafe(24)
    runner = web.AppRunner(
        build_app(PageController(context, private_display=private_display), token), access_log=None
    )
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, port, token
