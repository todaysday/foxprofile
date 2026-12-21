"""Offline integration: real Camoufox adapters and Myuri, recording driver/DOM only."""

import asyncio
import math
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from camoucat import async_api
from camoucore.launcher import _humanize_playwright as adapter
from myuri import actions as myuri_actions
from myuri import profile_from_seed
from myuri.page_functions import SCROLL_PLAN_JS
from playwright.async_api import BrowserContext, Frame, Keyboard, Locator, Mouse, Page

from src.services.browser import runner
from src.services.browser.control import PageController

SEED = 1234
TEXT = "Hello, Việt 🌿!"


class VirtualClock:
    def __init__(self):
        self.seconds = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.seconds

    async def sleep(self, seconds):
        assert seconds > 0
        self.sleeps.append(seconds)
        # Progress even when converting milliseconds produces a rounding remainder.
        self.seconds = math.nextafter(self.seconds + seconds, math.inf)


class RecordingPage:
    """Real Playwright API objects backed by an already focused, visible field."""

    def __init__(self, clock):
        self._loop = asyncio.get_running_loop()
        self.clock = clock
        self.events = []
        self.calls = []
        self.url = "about:blank"
        self.api = Page(self)
        self.keyboard = Keyboard(
            SimpleNamespace(
                _loop=self._loop,
                down=self.key_down,
                up=self.key_up,
                insert_text=self.insert_text,
            )
        )
        self.mouse = Mouse(SimpleNamespace(_loop=self._loop))
        self.main_frame = Frame(SimpleNamespace(_loop=self._loop, page=self.api))

    async def key_down(self, key):
        self.events.append((self.clock.seconds * 1000, "down", key))

    async def key_up(self, key):
        self.events.append((self.clock.seconds * 1000, "up", key))

    async def insert_text(self, text):
        self.events.append((self.clock.seconds * 1000, "insert", text))

    def is_closed(self):
        return False

    async def title(self):
        return "Typing fixture"

    async def evaluate(self, expression, arg=None):
        assert expression == adapter._VIEWPORT
        return [800, 600]

    def locator(self, selector, **_kwargs):
        async def evaluate(expression, arg=None, **_kwargs):
            if expression == adapter._FRAME_ORIGIN:
                return None
            if expression == adapter.FILL_NEEDS_CLICK:
                return False
            assert expression == SCROLL_PLAN_JS
            return {"inView": True, "hoverX": 100, "hoverY": 100, "region": None, "box": None}

        async def fill(value, **_kwargs):
            self.calls.append(("fill", value))

        async def focus(**_kwargs):
            self.calls.append(("focus", selector))

        impl = SimpleNamespace(
            _loop=self._loop, page=self.api, evaluate=evaluate, fill=fill, focus=focus
        )
        locator = Locator(impl)
        impl.first = locator
        return locator


@pytest.fixture
def stock_myuri(monkeypatch):
    # Camoufox patches shared Playwright classes; restore both methods and registry.
    for name in adapter._LOCATOR_FLOWS:
        monkeypatch.setattr(Locator, name, getattr(Locator, name))
    monkeypatch.setattr(adapter, "_LOCATOR_ORIGINALS", adapter._LOCATOR_ORIGINALS.copy())
    for name in adapter._PAGE_ROUTES:
        monkeypatch.setattr(Frame, name, getattr(Frame, name))
    if adapter._ROUTED_FRAMES not in Frame.__dict__:
        monkeypatch.setattr(Frame, adapter._ROUTED_FRAMES, False, raising=False)
        monkeypatch.delattr(Frame, adapter._ROUTED_FRAMES)

    clock = VirtualClock()
    monkeypatch.setattr(adapter, "time", SimpleNamespace(monotonic=clock.monotonic))
    monkeypatch.setattr(adapter, "asyncio", SimpleNamespace(sleep=clock.sleep))
    monkeypatch.setattr(adapter, "secrets", SimpleNamespace(randbits=lambda _bits: SEED))
    monkeypatch.setattr(runner, "runtime_executable", lambda _engine: None)

    plans = []
    real_plan_type = myuri_actions.plan_type

    def record_plan(text, rng, **kwargs):
        steps = real_plan_type(text, rng, **kwargs)
        plans.append(steps)
        return steps

    monkeypatch.setattr(myuri_actions, "plan_type", record_plan)
    return clock, plans


@pytest.mark.parametrize("os_name", ["windows", "macos", "linux"])
@pytest.mark.parametrize("action", ["type", "keyboard_type"])
def test_control_uses_stock_myuri_after_launch_on_existing_and_new_pages(
    monkeypatch, stock_myuri, os_name, action
):
    clock, plans = stock_myuri

    async def run():
        listeners = {}
        pages = [RecordingPage(clock)]

        async def new_page():
            page = RecordingPage(clock)
            pages.append(page)
            impl.pages.append(page.api)
            listeners["page"](page.api)
            return page.api

        impl = SimpleNamespace(
            _loop=asyncio.get_running_loop(),
            pages=[pages[0].api],
            on=lambda event, callback: listeners.__setitem__(event, callback),
            new_page=new_page,
        )
        context = BrowserContext(impl)
        launch = AsyncMock(return_value=(context, os_name))
        monkeypatch.setattr(async_api, "_new_browser", launch)
        launched = await async_api.AsyncNewBrowser(
            None, persistent_context=True, **runner.camoufox_runtime_options(True)
        )
        launch.assert_awaited_once()
        args = launch.await_args.args
        assert args[:5] == (None, None, True, None, True)
        assert args[6]["humanize"] is True
        assert args[7] is False  # telemetry
        controller = PageController(launched)

        for opened_later in (False, True):
            if opened_later:
                await controller.tab_new()
            page = pages[-1]
            actions = getattr(page.api, adapter._ACTIONS)
            assert actions.asynchronous and actions.os == os_name
            assert actions.parts == {}
            assert actions.settings == profile_from_seed(
                SEED, {"scroll": {"device": "mouse"}}, os_name
            )
            start = clock.seconds * 1000
            params = {"text": TEXT}
            if action == "type":
                params["selector"] = "#message"
            result = await controller.dispatch(action, params)

            assert result == {"url": "about:blank", "title": "Typing fixture"}
            assert len(plans) == len(pages)
            plan = plans[-1]
            assert [(kind, key) for _, kind, key in page.events] == [
                (kind, key) for _, kind, key in plan
            ]
            assert [at for at, _, _ in page.events] == pytest.approx(
                [start + at for at, _, _ in plan]
            )
            assert {kind for _, kind, _ in page.events} == {"down", "up", "insert"}
            assert plan[-1][0] > 0
            assert page.calls == ([("fill", ""), ("focus", "#message")] if action == "type" else [])

        assert clock.sleeps and all(delay > 0 for delay in clock.sleeps)
        assert len(set(clock.sleeps)) > 1
        assert plans[0] != plans[1]  # The browser's stock random stream continues across tabs.

    asyncio.run(run())
