"""Viewer operations inside the browser subprocess."""

import asyncio
import base64
import math
import os
import re
from typing import Any

from playwright.async_api import Error as PlaywrightError

from src.services.browser.control import MAX_TEXT, ControlError, PageController


def cursor_position(page: Any) -> dict[str, float] | None:
    # Camoucore binds Myuri Actions per page. Never ask the browser to move or evaluate.
    actions = getattr(page, "_camoucore_actions", None)
    point = getattr(actions, "cursor", None)
    x, y = getattr(point, "x", None), getattr(point, "y", None)
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y)):
        return None
    return {"x": x, "y": y}


async def _scroll_metrics(page: Any) -> list[int] | None:
    try:
        async with asyncio.timeout(0.45):
            values = await page.evaluate("""() => {
                const root = document.scrollingElement;
                return root && [Math.round(root.scrollTop), root.clientHeight, root.scrollHeight];
            }""")
    except (PlaywrightError, TimeoutError):
        return None
    if not isinstance(values, list) or len(values) != 3:
        return None
    if not all(type(value) is int and 0 <= value <= 2**31 - 1 for value in values):
        return None
    return values


async def capture_frame(page: Any, *, timeout_ms: int = 8000) -> dict[str, Any]:
    webp, metrics = await asyncio.gather(
        page.screenshot(type="webp", quality=90, scale="css", timeout=timeout_ms), _scroll_metrics(page)
    )
    return {"webp_base64": base64.b64encode(webp).decode(), "scroll": metrics, "cursor": cursor_position(page)}


async def capture_after_click(page: Any) -> dict[str, Any]:
    try:
        return await capture_frame(page, timeout_ms=1800)
    except PlaywrightError:
        # A navigation can interrupt capture. The click already succeeded.
        return {"frame_pending": True}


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


async def read_clipboard(controller: PageController, selection: bool = False) -> dict[str, str]:
    """Read an explicit selection or this run's private X11 clipboard."""
    if selection or not controller._private_display:
        page = await controller._page()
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
        text = await _read_private_clipboard(controller._private_display)
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise ControlError("Clipboard text exceeds the limit")
    return {"text": text}
