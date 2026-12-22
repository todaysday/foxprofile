import asyncio
from types import SimpleNamespace

import pytest

from foxprofile_ext.viewer_runner import ViewerController


@pytest.mark.asyncio
async def test_sample_pending_click_without_waiting_or_evaluating(monkeypatch):
    moving = asyncio.Event()
    release = asyncio.Event()

    async def click(x, y):
        moving.set()
        await release.wait()

    async def no_menu(*args):
        return None

    page = SimpleNamespace(is_closed=lambda: False, mouse=SimpleNamespace(click=click))
    controller = ViewerController(SimpleNamespace(pages=[page]))
    monkeypatch.setattr(controller, "_viewer_menu", no_menu)
    monkeypatch.setattr(controller, "_describe", no_menu)
    task = asyncio.create_task(controller.dispatch("click_at", {"viewer": True, "x": 90, "y": 70}))
    await asyncio.wait_for(moving.wait(), timeout=2)
    try:
        assert await controller.dispatch("viewer_cursor", {}) is None
        page._camoucore_actions = SimpleNamespace(cursor=SimpleNamespace(x=20, y=10))
        assert await controller.dispatch("viewer_cursor", {}) == {"x": 20, "y": 10}
        page._camoucore_actions.cursor.x = 40
        assert await controller.dispatch("viewer_cursor", {}) == {"x": 40, "y": 10}
        assert not task.done()
    finally:
        release.set()
        await task
    assert await controller.dispatch("viewer_cursor", {}) is None
