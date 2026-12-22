"""Controller for the protected interactive Camoufox child process."""

from __future__ import annotations

import asyncio
import runpy
from typing import Any

from playwright.async_api import Error as PlaywrightError

from src.services.browser import control

from .manual.popup import native_popup
from .viewer_control import capture_after_click, capture_frame, cursor_position


class ViewerController(control.PageController):
    ACTIONS = (*control.PageController.ACTIONS, "viewer_cursor", "viewer_scroll", "viewer_pointer")

    _pointer_page: Any = None

    async def _page(self) -> Any:
        page = await super()._page()
        if page is not self._pointer_page:
            # Myuri stores its last move per page. A tab switch keeps the window pointer.
            point = cursor_position(self._pointer_page)
            actions = getattr(page, "_camoucore_actions", None)
            moved = getattr(actions, "moved", None)
            if point and callable(moved):
                moved(point["x"], point["y"])
            self._pointer_page = page
        return page

    async def viewer_pointer(
        self, kind: str, x: float | None = None, y: float | None = None,
        delta_x: float | None = None, delta_y: float | None = None,
    ) -> dict[str, Any]:
        page = await self._page()
        if kind == "wheel" and delta_x is not None and delta_y is not None:
            # A trackpad scroll must not start a Myuri pointer trajectory.
            await page.mouse.wheel(delta_x, delta_y)
            return {}
        if x is None or y is None or kind not in ("double", "right", "middle"):
            raise control.ControlError("Invalid Viewer pointer request")
        if kind == "double":
            await page.mouse.dblclick(x, y)
        else:
            await page.mouse.click(x, y, button=kind)
        if kind == "right" and self._private_display:
            await asyncio.sleep(0.1)
            if await native_popup(self._private_display):
                return {"native_popup": True}
        return await capture_after_click(page)

    async def viewer_scroll(self, top: int) -> dict[str, Any]:
        page = await self._page()
        await page.evaluate(
            "top => document.scrollingElement?.scrollTo({top, behavior: 'instant'})", top
        )
        try:
            return await capture_frame(page)
        except PlaywrightError:
            # The scroll has completed. Only the image may need a retry.
            return {"frame_pending": True}

    async def viewer_cursor(self) -> dict[str, float] | None:
        page = self._current
        if page is None or page.is_closed():
            return None
        return cursor_position(page)


if __name__ == "__main__":
    # Only this child owns the binding. Keep the original CLI, lifecycle and control token.
    control.PageController = ViewerController
    runpy.run_module("src.services.browser.runner", run_name="__main__", alter_sys=True)
