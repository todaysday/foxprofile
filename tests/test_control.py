import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

from src.services.browser.control import ControlError, PageController, _check_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("example.com", "https://example.com"),
        ("http://a.vn/x", "http://a.vn/x"),
        ("about:blank", "about:blank"),
        ("localhost:8080/x", "https://localhost:8080/x"),
    ],
)
def test_allowed_urls(url, expected):
    assert _check_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "file:///C:/Windows/win.ini",
        "view-source:https://a.com",
        "javascript:alert(1)",
        "chrome://x",
        "about:config",
        "about:logins",
        "data:text/html,<script>alert(1)</script>",
    ],
)
def test_blocked_urls(url):
    with pytest.raises(ControlError):
        _check_url(url)


class FakePage:
    def __init__(self, url="about:blank"):
        self.url = url
        self.closed = False

    def is_closed(self):
        return self.closed

    async def title(self):
        return "T"

    async def goto(self, url, wait_until="load"):
        self.url = url

    async def close(self):
        self.closed = True

    async def bring_to_front(self):
        pass


class FakeContext:
    def __init__(self, n=1):
        self.pages = [FakePage(f"https://p{i}.test/") for i in range(n)]

    async def new_page(self):
        page = FakePage()
        self.pages.append(page)
        return page


def run(coro):
    return asyncio.run(coro)


def test_dispatch_rejects_unknown_action_and_bad_params():
    c = PageController(FakeContext())
    with pytest.raises(ControlError, match="Unknown action"):
        run(c.dispatch("rm_rf", {}))
    with pytest.raises(ControlError, match="Invalid parameters"):
        run(c.dispatch("navigate", {"nope": 1}))


def test_navigate_uses_active_tab():
    ctx = FakeContext(2)
    c = PageController(ctx)
    result = run(c.dispatch("navigate", {"url": "example.com"}))
    assert result == {"url": "https://example.com", "title": "T"}
    assert ctx.pages[-1].url == "https://example.com"


def test_gesture_wheel_uses_viewport_position_and_delta():
    controller = PageController(FakeContext())
    page = controller._context.pages[0]
    page.mouse = Mock(move=AsyncMock(), wheel=AsyncMock())

    result = run(
        controller.dispatch(
            "gesture",
            {
                "kind": "wheel",
                "x": 12,
                "y": 34,
                "delta_x": -2,
                "delta_y": 120,
            },
        )
    )

    assert page.mouse.mock_calls == [call.move(12, 34), call.wheel(-2, 120)]
    assert result == {"url": page.url, "title": "T"}


def test_gesture_drag_interpolates_and_releases_mouse():
    controller = PageController(FakeContext())
    page = controller._context.pages[0]
    page.mouse = Mock(move=AsyncMock(), down=AsyncMock(), up=AsyncMock())

    run(
        controller.dispatch(
            "gesture",
            {
                "kind": "drag",
                "x": 10,
                "y": 20,
                "end_x": 30,
                "end_y": 40,
            },
        )
    )

    assert page.mouse.down.await_count == 1
    assert page.mouse.move.await_count == 11
    assert page.mouse.move.await_args_list[0] == call(10, 20)
    assert page.mouse.move.await_args_list[-1] == call(30, 40)
    page.mouse.up.assert_awaited_once()


def test_gesture_drag_releases_mouse_when_interpolation_fails():
    controller = PageController(FakeContext())
    page = controller._context.pages[0]
    page.mouse = Mock(move=AsyncMock(), down=AsyncMock(), up=AsyncMock())
    page.mouse.move.side_effect = [None, RuntimeError("move failed")]

    with pytest.raises(RuntimeError, match="move failed"):
        run(
            controller.dispatch(
                "gesture",
                {
                    "kind": "drag",
                    "x": 10,
                    "y": 20,
                    "end_x": 30,
                    "end_y": 40,
                },
            )
        )

    page.mouse.up.assert_awaited_once()


def test_tabs_select_and_close():
    ctx = FakeContext(2)
    c = PageController(ctx)
    tabs = run(c.dispatch("tab_select", {"index": 0}))["tabs"]
    assert [t["active"] for t in tabs] == [True, False]
    tabs = run(c.dispatch("tab_close", {"index": 0}))["tabs"]
    assert [t["url"] for t in tabs] == ["https://p1.test/"]
    with pytest.raises(ControlError, match="last tab"):
        run(c.dispatch("tab_close", {"index": 0}))
    with pytest.raises(ControlError, match="No tab"):
        run(c.dispatch("tab_select", {"index": 5}))


# ---------------------------------------------------------------------------
# Percent-encoded scheme bypass (fix 3)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "%66ile:///C:/Windows/win.ini",  # decodes to file:///...
        "java%73cript:alert(1)",  # decodes to javascript:...
        "%76iew-source:https://a.com",  # decodes to view-source:...
    ],
)
def test_percent_encoded_blocked_schemes(url):
    """Percent-encoded disallowed schemes must be caught before scheme detection."""
    with pytest.raises(ControlError):
        _check_url(url)


@pytest.mark.parametrize("url", ["[", "[]", "[::1", "http://[::1"])
def test_malformed_url_is_a_control_error(url):
    with pytest.raises(ControlError):
        _check_url(url)


@pytest.fixture
def typing_control():
    context = FakeContext()
    page = context.pages[0]
    field = Mock(fill=AsyncMock(), press_sequentially=AsyncMock(), press=AsyncMock())
    page.locator = Mock(return_value=SimpleNamespace(first=field))
    page.keyboard = Mock(type=AsyncMock(), insert_text=AsyncMock(), press=AsyncMock())
    return PageController(context), page, field


@pytest.mark.parametrize(
    ("clear", "submit", "text"),
    [
        (True, False, "Hello, мир 👋"),
        (False, False, " appended text "),
        (True, True, "replacement"),
        (False, True, "append and submit"),
        (True, False, ""),
        (True, True, ""),
    ],
)
def test_type_clears_only_then_types_without_overriding_delays(typing_control, clear, submit, text):
    controller, page, field = typing_control
    result = run(
        controller.dispatch(
            "type",
            {
                "selector": "#message",
                "text": text,
                "clear": clear,
                "submit": submit,
                "timeout": 2345,
            },
        )
    )

    expected = [call.fill("", timeout=2345)] if clear else []
    expected.append(call.press_sequentially(text, timeout=2345))
    if submit:
        expected.append(call.press("Enter"))
    assert field.mock_calls == expected
    page.locator.assert_called_once_with("#message")
    assert page.keyboard.mock_calls == []
    assert result == {"url": page.url, "title": "T"}


@pytest.mark.parametrize("failed_method", ["fill", "press_sequentially"])
def test_type_does_not_submit_after_input_failure(typing_control, failed_method):
    controller, _, field = typing_control
    getattr(field, failed_method).side_effect = RuntimeError("input failed")

    with pytest.raises(RuntimeError, match="input failed"):
        run(controller.dispatch("type", {"selector": "#message", "text": "hello", "submit": True}))

    field.press.assert_not_awaited()
    if failed_method == "fill":
        field.press_sequentially.assert_not_awaited()


@pytest.mark.parametrize("text", ["", "  Hello, мир 👋\nnext line  "])
def test_keyboard_type_uses_focused_keyboard_without_overriding_delays(typing_control, text):
    controller, page, field = typing_control
    result = run(controller.dispatch("keyboard_type", {"text": text}))

    assert page.keyboard.mock_calls == [call.type(text)]
    page.locator.assert_not_called()
    assert field.mock_calls == []
    assert result == {"url": page.url, "title": "T"}


def test_clipboard_never_uses_host_display(monkeypatch):
    from foxprofile_ext import viewer_control

    monkeypatch.setenv("DISPLAY", ":0")
    read = AsyncMock(return_value="Київ 🎉")
    monkeypatch.setattr(viewer_control, "_read_private_clipboard", read)
    context = FakeContext()
    context.pages[0].main_frame = SimpleNamespace(
        child_frames=[], evaluate=AsyncMock(return_value="")
    )
    assert asyncio.run(PageController(context).clipboard()) == {"text": ""}
    read.assert_not_called()
    controller = PageController(context, private_display=":92")
    assert asyncio.run(controller.clipboard()) == {"text": "Київ 🎉"}
    read.assert_awaited_once_with(":92")
    with pytest.raises(ControlError):
        asyncio.run(controller.dispatch("clipboard", {"display": ":0"}))


def test_viewer_capture_timeout_does_not_replay_click():
    from playwright.async_api import TimeoutError as CaptureTimeout

    controller = PageController(FakeContext())
    page = asyncio.run(controller._page())
    page.mouse = AsyncMock()
    page.evaluate = AsyncMock(return_value=[0, 600, 1200])
    page.screenshot = AsyncMock(side_effect=CaptureTimeout("slow"))
    assert asyncio.run(controller.click_at(10, 20, include_frame=True)) == {"frame_pending": True}
    page.mouse.click.assert_awaited_once_with(10, 20)


def test_viewer_scroll_metrics():
    import io

    from PIL import Image
    from playwright.async_api import Error

    from foxprofile_ext.viewer_control import capture_frame
    from foxprofile_ext.viewer_frames import viewer_frame

    buf = io.BytesIO()
    Image.new("RGB", (10, 12)).save(buf, format="WEBP", quality=90)
    page = SimpleNamespace(screenshot=AsyncMock(return_value=buf.getvalue()), evaluate=AsyncMock())
    page.evaluate.return_value = [140, 635, 3000]
    page._camoucore_actions = SimpleNamespace(cursor=SimpleNamespace(x=50, y=62))
    headers = viewer_frame(run(capture_frame(page))).headers
    page.screenshot.assert_awaited_once_with(type="webp", quality=90, scale="css", timeout=8000)
    assert headers["X-Viewer-Scroll"] == "140,635,3000"
    assert headers["X-Viewer-Cursor"] == "50,62"
    page.evaluate.side_effect = Error("navigation")
    assert "X-Viewer-Scroll" not in viewer_frame(run(capture_frame(page))).headers
