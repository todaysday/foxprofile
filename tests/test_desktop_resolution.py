from contextlib import contextmanager
from types import SimpleNamespace

import flet as ft

from src.core.strings import get_string
from src.models.profile import RESOLUTION_PRESETS, RESOLUTIONS_BY_OS
from src.ui.actions.profile import edit_profile
from src.ui.components.profile_card import _device
from src.ui.dialogs.profile import open_profile_dialog


class FakePage:
    def __init__(self):
        self.dialogs = []

    def show_dialog(self, dialog):
        self.dialogs.append(dialog)

    def update(self):
        pass


def controls(root):
    yield root
    for name in ("content", "controls", "title", "actions"):
        value = getattr(root, name, None)
        if isinstance(value, ft.Control):
            yield from controls(value)
        elif isinstance(value, list):
            for child in value:
                if isinstance(child, ft.Control):
                    yield from controls(child)


def test_create_uses_only_ranges_and_saves_selected_preset():
    page = FakePage()
    saved = []
    open_profile_dialog(page, SimpleNamespace(), lambda *values: saved.append(values))
    dialog = page.dialogs[0]
    name_field = next(c for c in controls(dialog) if isinstance(c, ft.TextField))
    name_field.value = "Resolution test"
    dropdown = next(
        c for c in controls(dialog) if isinstance(c, ft.Dropdown) and c.value == "small"
    )
    assert tuple(option.key for option in dropdown.options) == ("small", "medium", "large", "auto")
    dropdown.value = "large"
    submit = next(
        c
        for c in controls(dialog)
        if isinstance(c, ft.Button) and c.content == get_string("create_profile_btn")
    )
    submit.on_click(None)
    assert saved[0][-2:] == ("large", False)


def test_create_resolution_ranges_all_os_default_to_small():
    page = FakePage()
    open_profile_dialog(page, SimpleNamespace(), lambda *_: None)
    dialog = page.dialogs[0]
    dropdowns = [c for c in controls(dialog) if isinstance(c, ft.Dropdown)]
    os_dropdown = next(c for c in dropdowns if c.value == "windows")
    resolution = next(c for c in dropdowns if c.value == "small")

    for os_type in ("macos", "linux"):
        os_dropdown.value = os_type
        os_dropdown.on_select(None)
        assert resolution.value == "small"
        assert tuple(option.key for option in resolution.options) == (*RESOLUTION_PRESETS, "auto")


def test_resolution_dropdown_disabled_for_running_or_chrome_profile():
    for profile, running in [
        (
            SimpleNamespace(
                name="Running",
                engine="camoufox",
                resolution="1440x900",
                proxy="",
                os_type="linux",
                timezone="",
                locale="",
            ),
            True,
        ),
        (
            SimpleNamespace(
                name="Chrome",
                engine="chrome",
                resolution="auto",
                proxy="",
                os_type="linux",
                timezone="",
                locale="",
            ),
            False,
        ),
    ]:
        page = FakePage()
        open_profile_dialog(page, SimpleNamespace(), lambda *_: None, profile, is_running=running)
        dropdown = next(
            c
            for c in controls(page.dialogs[0])
            if isinstance(c, ft.Dropdown) and c.value == profile.resolution
        )
        assert dropdown.disabled


def test_ublock_switch_defaults_off_preserves_true_and_hides_for_chrome():
    page = FakePage()
    open_profile_dialog(page, SimpleNamespace(), lambda *_: None)
    switch = next(c for c in controls(page.dialogs[0]) if isinstance(c, ft.Switch))
    assert not switch.value and switch.visible

    profile = SimpleNamespace(
        name="With blocker",
        engine="camoufox",
        ublock_enabled=True,
        resolution="auto",
        proxy="",
        os_type="linux",
        timezone="",
        locale="",
    )
    open_profile_dialog(page, SimpleNamespace(), lambda *_: None, profile)
    switch = next(c for c in controls(page.dialogs[-1]) if isinstance(c, ft.Switch))
    assert switch.value and switch.visible

    profile.engine = "chrome"
    open_profile_dialog(page, SimpleNamespace(), lambda *_: None, profile)
    switch = next(c for c in controls(page.dialogs[-1]) if isinstance(c, ft.Switch))
    assert not switch.visible
    dropdown = next(
        c for c in controls(page.dialogs[-1]) if isinstance(c, ft.Dropdown) and c.value == "chrome"
    )
    dropdown.on_select(None)
    assert switch.value is True


def test_edit_lists_os_resolutions_and_keeps_auto_as_disabled_original():
    profile = SimpleNamespace(
        name="Auto",
        ublock_enabled=True,
        engine="camoufox",
        resolution="auto",
        proxy="",
        os_type="macos",
        timezone="",
        locale="",
        fingerprint={"screen": "1366x768"},
    )
    page = FakePage()
    saved = []
    open_profile_dialog(page, SimpleNamespace(), lambda *values: saved.append(values), profile)
    dialog = page.dialogs[0]
    resolution = next(
        c for c in controls(dialog) if isinstance(c, ft.Dropdown) and c.value == "auto"
    )
    assert tuple(option.key for option in resolution.options) == (
        "auto",
        *RESOLUTIONS_BY_OS["macos"],
    )
    assert resolution.options[0].disabled
    assert resolution.options[0].text == get_string("resolution_auto_saved", value="1366x768")

    save = next(
        c
        for c in controls(dialog)
        if isinstance(c, ft.Button) and c.content == get_string("save_changes")
    )
    save.on_click(None)
    assert saved[0][-2:] == ("auto", True)


def test_edit_keeps_explicit_resolution_outside_selected_os_choices():
    profile = SimpleNamespace(
        name="Saved",
        engine="camoufox",
        resolution="1344x756",
        proxy="",
        os_type="windows",
        timezone="",
        locale="",
    )
    page = FakePage()
    open_profile_dialog(page, SimpleNamespace(), lambda *_: None, profile)
    dialog = page.dialogs[0]
    dropdowns = [c for c in controls(dialog) if isinstance(c, ft.Dropdown)]
    os_dropdown = next(c for c in dropdowns if c.value == "windows")
    resolution = next(c for c in dropdowns if c.value == "1344x756")
    os_dropdown.value = "macos"
    os_dropdown.on_select(None)
    assert resolution.value == "1344x756"
    assert "1344x756" not in RESOLUTIONS_BY_OS["macos"]
    assert resolution.options[0].key == "1344x756"
    assert resolution.options[0].disabled


def test_profile_card_prefers_explicit_resolution_then_saved_summary():
    profile = SimpleNamespace(engine="camoufox", os_type="linux", resolution="1600x900")
    explicit = [
        c.value for c in controls(_device(profile, "saved device")) if isinstance(c, ft.Text)
    ]
    assert "1600x900" in explicit

    profile.resolution = "auto"
    summary = [
        c.value for c in controls(_device(profile, "1280x720 · 8 cores")) if isinstance(c, ft.Text)
    ]
    assert "1280x720 · 8 cores" in summary


def test_edit_holds_exclusive_lock_only_when_resolution_changes():
    profile = SimpleNamespace(
        name="Desktop",
        proxy="",
        os_type="linux",
        timezone="",
        locale="",
        engine="camoufox",
        resolution="auto",
    )
    manager = SimpleNamespace(
        profiles={"Desktop": profile},
        update_profile=lambda *_args, **_kwargs: True,
    )

    class Launcher:
        locks = 0

        def is_running(self, _name):
            return False

        @contextmanager
        def exclusive(self, _name):
            self.locks += 1
            yield

    launcher = Launcher()

    def submit(resolution):
        page = FakePage()
        edit_profile(
            page, "Desktop", manager, launcher, SimpleNamespace(), lambda _: None, lambda: None
        )
        dialog = page.dialogs[0]
        dropdown = next(
            c for c in controls(dialog) if isinstance(c, ft.Dropdown) and c.value == "auto"
        )
        dropdown.value = resolution
        save = next(
            c
            for c in controls(dialog)
            if isinstance(c, ft.Button) and c.content == get_string("save_changes")
        )
        save.on_click(None)

    submit("auto")
    assert launcher.locks == 0
    submit("1440x900")
    assert launcher.locks == 1
