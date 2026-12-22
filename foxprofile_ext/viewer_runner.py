"""Controller for the protected interactive Camoufox child process."""

from __future__ import annotations

import runpy
from typing import Any

from src.services.browser import control

from .viewer_control import cursor_position


class ViewerController(control.PageController):
    ACTIONS = (*control.PageController.ACTIONS, "viewer_cursor")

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

    async def viewer_cursor(self) -> dict[str, float] | None:
        page = self._current
        if page is None or page.is_closed():
            return None
        return cursor_position(page)


if __name__ == "__main__":
    # Only this child owns the binding. Keep the original CLI, lifecycle and control token.
    control.PageController = ViewerController
    runpy.run_module("src.services.browser.runner", run_name="__main__", alter_sys=True)
