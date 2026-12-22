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
    assert await controller.dispatch("viewer_cursor", {}) == {"x": 40, "y": 10}
    page.is_closed = lambda: True
    assert await controller.dispatch("viewer_cursor", {}) is None


@pytest.mark.asyncio
async def test_pointer_belongs_to_window_across_tab_changes():
    from unittest.mock import AsyncMock

    def tab():
        actions = SimpleNamespace(cursor=None)

        def moved(x, y):
            actions.cursor = SimpleNamespace(x=x, y=y)

        actions.moved = moved
        return SimpleNamespace(
            is_closed=lambda: False, title=AsyncMock(return_value="tab"), url="about:blank",
            bring_to_front=AsyncMock(), _camoucore_actions=actions,
        )

    first, second = tab(), tab()
    controller = ViewerController(SimpleNamespace(pages=[first, second]))
    await controller.tab_select(0)
    first._camoucore_actions.moved(27, 83)
    await controller.tab_select(1)
    assert await controller.viewer_cursor() == {"x": 27, "y": 83}
    second._camoucore_actions.moved(209, 158)
    await controller.tab_select(0)
    assert await controller.viewer_cursor() == {"x": 209, "y": 158}
    other = ViewerController(SimpleNamespace(pages=[tab()]))
    await other.tab_select(0)
    assert await other.viewer_cursor() is None
