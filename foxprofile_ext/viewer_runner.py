"""Controller for the protected interactive Camoufox child process."""

from __future__ import annotations

import math
import runpy
from typing import Any

from src.services.browser import control


class ViewerController(control.PageController):
    ACTIONS = (*control.PageController.ACTIONS, "viewer_cursor")
    _viewer_click = False

    async def dispatch(self, action: str, params: dict[str, Any]) -> Any:
        if action != "click_at" or not params.get("viewer") or params.get("menu_id") is not None:
            return await super().dispatch(action, params)
        self._viewer_click = True
        try:
            return await super().dispatch(action, params)
        finally:
            self._viewer_click = False

    async def viewer_cursor(self) -> dict[str, float] | None:
        page = self._current
        if not self._viewer_click or page is None or page.is_closed():
            return None
        # Camoucore binds Myuri Actions per page. Never ask the browser to move or evaluate.
        actions = getattr(page, "_camoucore_actions", None)
        point = getattr(actions, "cursor", None)
        x, y = getattr(point, "x", None), getattr(point, "y", None)
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y)):
            return None
        return {"x": x, "y": y}


if __name__ == "__main__":
    # Only this child owns the binding. Keep the original CLI, lifecycle and control token.
    control.PageController = ViewerController
    runpy.run_module("src.services.browser.runner", run_name="__main__", alter_sys=True)
