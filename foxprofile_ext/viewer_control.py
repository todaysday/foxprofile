"""Viewer operations inside the browser subprocess."""

import asyncio
import base64
import os
import re
from typing import Any

from playwright.async_api import Error as PlaywrightError

from src.services.browser.control import MAX_TEXT, ControlError, PageController


async def capture_frame(page: Any) -> dict[str, str]:
    png = await page.screenshot(type="png", scale="css", timeout=1800)
    return {"png_base64": base64.b64encode(png).decode()}


async def capture_after_click(page: Any) -> dict[str, Any]:
    try:
        return await capture_frame(page)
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
