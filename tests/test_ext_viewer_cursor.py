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


@pytest.mark.asyncio
async def test_viewer_scroll_captures_same_page_once():
    from unittest.mock import AsyncMock

    from playwright.async_api import TimeoutError as CaptureTimeout

    page = SimpleNamespace(is_closed=lambda: False, evaluate=AsyncMock(return_value=[120, 600, 2000]),
                           screenshot=AsyncMock(return_value=b"webp"))
    controller = ViewerController(SimpleNamespace(pages=[page]))
    result = await controller.dispatch("viewer_scroll", {"top": 120})
    assert result["scroll"] == [120, 600, 2000]
    assert page.evaluate.await_args_list[0].args[1] == 120
    page.screenshot.assert_awaited_once()
    page.screenshot.side_effect = CaptureTimeout("slow")
    assert await controller.dispatch("viewer_scroll", {"top": 200}) == {"frame_pending": True}
    assert [c.args[1] for c in page.evaluate.await_args_list if len(c.args) == 2] == [120, 200]


@pytest.mark.asyncio
async def test_viewer_pointer_buttons_wheel_and_native_popup(monkeypatch):
    from unittest.mock import AsyncMock

    from foxprofile_ext import viewer_runner

    mouse = AsyncMock()
    page = SimpleNamespace(is_closed=lambda: False, mouse=mouse)
    controller = ViewerController(SimpleNamespace(pages=[page]), private_display=":123")
    capture = AsyncMock(return_value={"webp_base64": "frame"})
    monkeypatch.setattr(viewer_runner, "capture_after_click", capture)
    popup = AsyncMock(side_effect=[False, True])
    monkeypatch.setattr(viewer_runner, "native_popup", popup)
    await controller.viewer_pointer("wheel", delta_x=3, delta_y=-25)
    mouse.wheel.assert_awaited_once_with(3, -25)
    mouse.move.assert_not_awaited()
    await controller.viewer_pointer("double", 7, 9)
    mouse.dblclick.assert_awaited_once_with(7, 9)
    await controller.viewer_pointer("middle", 1, 2)
    mouse.click.assert_awaited_once_with(1, 2, button="middle")
    assert await controller.viewer_pointer("right", 4, 5) == {"webp_base64": "frame"}
    assert await controller.viewer_pointer("right", 4, 5) == {"native_popup": True}
    mouse.click.assert_awaited_with(4, 5, button="right")
    popup.assert_awaited_with(":123")
    assert capture.await_count == 3


@pytest.mark.asyncio
async def test_popup_probe_only_checks_mapped_windows_on_private_display(monkeypatch):
    from foxprofile_ext.manual.popup import native_popup

    commands = []

    async def run(*args, **kwargs):
        commands.append(args)

        async def communicate():
            if "-children" in args:
                return b'     0x1 "Camoucat": ("Camoucat" "camoucat")  210x265+100+190  +100+190', b""
            if "-stats" in args:
                return state, b""
            return b"_NET_WM_WINDOW_TYPE(ATOM) = _NET_WM_WINDOW_TYPE_POPUP_MENU", b""

        return SimpleNamespace(communicate=communicate, returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", run)
    monkeypatch.delenv("XAUTHORITY", raising=False)
    assert not await native_popup(":17")
    monkeypatch.setenv("XAUTHORITY", "/private/test")
    assert not await native_popup("remote:17")
    assert not commands
    state = b"Map State: IsUnMapped"
    assert not await native_popup(":17")
    state = b"Map State: IsViewable"
    assert await native_popup(":17")
    assert all(cmd[1:3] == ("-display", ":17") for cmd in commands)
