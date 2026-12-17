from collections.abc import Callable

import flet as ft

from ...core.strings import get_string
from ...models.profile import Profile
from ...utils.proxy_parser import mask_proxy
from ..theme.colors import COLORS, FONT_DATA, FONT_SEMIBOLD
from ..theme.styles import DANGER_ICON_STYLE, ICON_STYLE
from .launch_button import build_launch_button

_OS_LABELS = {"windows": "WIN", "macos": "MAC", "linux": "LIN"}

# One column grid for the header and every row: (expand, fixed width).
COLUMNS = {
    "select": (None, 32),
    # Sized from real data: "shop-facebook-01", "1920x1080 · 12 CPU",
    # "198.51.100.40:1080", "America/Los_Angeles".
    "name": (9, None),
    "device": (11, None),
    "proxy": (9, None),
    "geo": (9, None),
    "status": (None, 100),
    # Launch button (112, wide enough for "Launch") + gap (8) + three 40px icon buttons.
    "actions": (None, 244),
}
ROW_HEIGHT = 58
_BUSY_STATES = {
    "reserved",
    "transferring",
    "starting",
    "stopping",
    "syncing",
    "uncertain",
    "recovering",
}
_STOP_AVAILABLE_STATES = _BUSY_STATES - {"stopping"}
_LOCATION_STRINGS = {"local": "personal_location_local", "remote": "personal_location_remote"}


def _cell(key: str, content: ft.Control | None) -> ft.Container:
    expand, width = COLUMNS[key]
    return ft.Container(content=content, expand=expand, width=width)


def build_header_row(
    all_selected: bool, any_selected: bool, on_select_all: Callable[[bool], None]
) -> ft.Container:
    def label(key: str) -> ft.Text:
        return ft.Text(
            get_string(key), size=12, font_family=FONT_SEMIBOLD, color=COLORS["text_dim"]
        )

    box = ft.Checkbox(
        value=all_selected,
        tooltip=get_string("deselect_page") if all_selected else get_string("select_page"),
        on_change=lambda e: on_select_all(not all_selected),
    )
    return ft.Container(
        height=40,
        padding=ft.Padding.symmetric(horizontal=14),
        bgcolor=COLORS["bg"],
        border=ft.Border.only(bottom=ft.BorderSide(1, COLORS["card_border"])),
        content=ft.Row(
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                _cell("select", box),
                _cell("name", label("col_profile")),
                _cell("device", label("col_device")),
                _cell("proxy", label("col_proxy")),
                _cell("geo", label("col_geo")),
                _cell("status", label("col_status")),
                _cell("actions", None),
            ],
        ),
    )


def build_profile_card(
    profile: Profile,
    is_loading: bool,
    is_running: bool,
    on_launch: Callable[[str], None],
    on_edit: Callable[[str], None],
    on_delete: Callable[[str], None],
    is_selected: bool = False,
    on_select: Callable[[str], None] | None = None,
    on_cookies: Callable[[str], None] | None = None,
    device: str = "",
    since: str = "",
    failed: bool = False,
    runtime_state: str | None = None,
) -> ft.Container:
    """One profile as a table row: identity, device, proxy, geo, stamp, actions."""
    if is_running:
        bg = COLORS["card_hover"]
    elif is_selected:
        bg = COLORS["card_selected_bg"]
    else:
        bg = COLORS["card_bg"]

    busy = runtime_state in _BUSY_STATES
    stop_available = is_running and runtime_state in _STOP_AVAILABLE_STATES
    launch_loading = is_loading and not stop_available
    location_key = _LOCATION_STRINGS.get(getattr(profile, "execution_location", None))
    location = get_string(location_key) if location_key else ""
    stamp_state = "starting" if runtime_state == "reserved" else runtime_state
    stamp_loading = launch_loading or busy
    stamp_running = is_running if runtime_state is None else runtime_state == "running"
    launch_time = since if stamp_running and not stamp_loading else ""
    status_details = " · ".join(filter(None, (launch_time, location)))

    return ft.Container(
        height=ROW_HEIGHT,
        padding=ft.Padding.symmetric(horizontal=14),
        bgcolor=bg,
        border=ft.Border.only(bottom=ft.BorderSide(1, COLORS["card_border"])),
        content=ft.Row(
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                _cell(
                    "select",
                    ft.Checkbox(
                        value=is_selected,
                        tooltip=get_string("tooltip_select"),
                        on_change=lambda _, n=profile.name: on_select(n) if on_select else None,
                    ),
                ),
                _cell(
                    "name",
                    ft.Text(
                        profile.name,
                        size=14,
                        font_family=FONT_SEMIBOLD,
                        color=COLORS["text_main"],
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=profile.name,
                    ),
                ),
                _cell("device", _device(profile, device)),
                _cell("proxy", _proxy(profile)),
                _cell("geo", _geo(profile)),
                _cell(
                    "status",
                    _stack(
                        ft.Container(
                            height=28,
                            alignment=ft.Alignment.CENTER_LEFT,
                            content=_stamp(stamp_loading, stamp_running, failed, stamp_state),
                        ),
                        _minor(
                            status_details or get_string("stamp_no_details"), data=bool(launch_time)
                        ),
                    ),
                ),
                _cell(
                    "actions",
                    ft.Row(
                        spacing=0,
                        alignment=ft.MainAxisAlignment.END,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            build_launch_button(
                                profile.name, launch_loading, is_running, on_launch
                            ),
                            ft.Container(width=8),
                            *_action_buttons(
                                profile.name,
                                is_running,
                                busy,
                                on_edit,
                                on_delete,
                                on_cookies,
                            ),
                        ],
                    ),
                ),
            ],
        ),
    )


def _data(text: str, size: float = 12.5, color: str | None = None) -> ft.Text:
    return ft.Text(
        text,
        size=size,
        font_family=FONT_DATA,
        color=color or COLORS["text_main"],
        no_wrap=True,
        overflow=ft.TextOverflow.ELLIPSIS,
    )


def _minor(text: str, data: bool = False) -> ft.Text:
    return ft.Text(
        text,
        size=11.5,
        font_family=FONT_DATA if data else None,
        color=COLORS["text_dim"],
        no_wrap=True,
        overflow=ft.TextOverflow.ELLIPSIS,
    )


def _stack(*lines: ft.Control) -> ft.Column:
    return ft.Column(spacing=1, alignment=ft.MainAxisAlignment.CENTER, controls=list(lines))


def _device(profile: Profile, device: str) -> ft.Row:
    chrome = profile.engine == "chrome"
    resolution = getattr(profile, "resolution", "auto")
    engine = ft.Text(
        "Chrome" if chrome else "Camoufox",
        size=13,
        font_family=FONT_SEMIBOLD if chrome else None,
        color=COLORS["sidebar"] if chrome else COLORS["text_main"],
    )
    return ft.Row(
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Container(
                width=38,
                height=22,
                border_radius=4,
                border=ft.Border.all(1, COLORS["text_sub"]),
                alignment=ft.Alignment(0, 0),
                tooltip=profile.os_type,
                content=ft.Text(
                    _OS_LABELS.get(profile.os_type, "OS"),
                    size=11,
                    font_family=FONT_DATA,
                    weight=ft.FontWeight.W_600,
                    color=COLORS["text_main"],
                ),
            ),
            ft.Container(
                expand=True,
                # Every row keeps two lines, so heights and baselines match.
                content=_stack(
                    engine,
                    _minor(
                        resolution if resolution != "auto" else device,
                        data=True,
                    )
                    if resolution != "auto" or device
                    else _minor(get_string("no_fingerprint_short")),
                ),
            ),
        ],
    )


def _proxy(profile: Profile) -> ft.Control:
    server = mask_proxy(profile.proxy)
    if not server:
        return _stack(
            ft.Text(get_string("direct_short"), size=13, color=COLORS["text_sub"]),
            _minor(get_string("no_proxy_short")),
        )
    scheme, _, rest = server.partition("://")
    return _stack(_data(rest), _minor(scheme.upper()))


def _geo(profile: Profile) -> ft.Column:
    follow = get_string("follows_ip")
    tz = (
        _data(profile.timezone)
        if profile.timezone
        else ft.Text(follow, size=13, color=COLORS["text_dim"])
    )
    locale = _minor(profile.locale, data=True) if profile.locale else _minor(follow)
    return _stack(tz, locale)


def _stamp(
    is_loading: bool,
    is_running: bool,
    failed: bool = False,
    runtime_state: str | None = None,
) -> ft.Control:
    """The entry stamp: a rotated rubber-stamp mark while a profile is live.

    State reads by form as well as ink: live is a double rule, starting a single
    thin rule set straight, failure a struck single rule in red.
    """
    if (failed or runtime_state == "unsaved") and not is_loading and not is_running:
        unsaved = runtime_state == "unsaved"
        failure_label = get_string("personal_state_unsaved" if unsaved else "stamp_failed")
        stamp_label = get_string("personal_state_unsaved_short") if unsaved else failure_label
        return ft.Container(
            rotate=ft.Rotate(-0.07),
            width=86,
            padding=ft.Padding.symmetric(horizontal=9, vertical=5),
            border_radius=6,
            border=ft.Border.all(1.5, COLORS["error"]),
            tooltip=failure_label,
            content=ft.Text(
                stamp_label.upper(),
                size=10.5,
                no_wrap=True,
                semantics_label=failure_label if unsaved else None,
                text_align=ft.TextAlign.CENTER,
                font_family=FONT_DATA,
                weight=ft.FontWeight.W_700,
                color=COLORS["error"],
                style=ft.TextStyle(
                    decoration=ft.TextDecoration.LINE_THROUGH, decoration_thickness=0.8
                ),
            ),
        )
    if is_loading:
        state_key = (
            f"personal_state_{runtime_state}" if runtime_state in _BUSY_STATES else "stamp_starting"
        )
        state_label = get_string(state_key)
        compact = runtime_state in {"recovering", "uncertain"}
        stamp_label = get_string(f"{state_key}_short") if compact else state_label
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=9, vertical=3),
            border_radius=6,
            border=ft.Border.all(1, COLORS["text_sub"]),
            tooltip=state_label if compact else None,
            content=ft.Text(
                stamp_label.upper(),
                size=10.5,
                no_wrap=True,
                semantics_label=state_label if compact else None,
                font_family=FONT_DATA,
                weight=ft.FontWeight.W_700,
                color=COLORS["text_sub"],
            ),
        )
    if not is_running:
        return ft.Text(get_string("stamp_idle"), size=13, color=COLORS["text_dim"])
    ink = COLORS["live"]
    # Double rule: an outer ring around the inked frame.
    return ft.Container(
        rotate=ft.Rotate(-0.07),
        padding=2,
        border_radius=8,
        border=ft.Border.all(1, ink),
        content=ft.Container(
            padding=ft.Padding.symmetric(horizontal=9, vertical=2),
            border_radius=6,
            border=ft.Border.all(1.5, ink),
            bgcolor=ft.Colors.with_opacity(0.35, "#FFFFFF"),
            content=ft.Text(
                get_string("stamp_live").upper(),
                size=10.5,
                font_family=FONT_DATA,
                weight=ft.FontWeight.W_700,
                color=ink,
                no_wrap=True,
            ),
        ),
    )


def _action_buttons(
    name: str,
    is_running: bool,
    is_busy: bool,
    on_edit: Callable[[str], None],
    on_delete: Callable[[str], None],
    on_cookies: Callable[[str], None] | None,
) -> list[ft.IconButton]:
    buttons = []
    if on_cookies:
        buttons.append(
            ft.IconButton(
                icon=ft.Icons.COOKIE_OUTLINED,
                icon_size=19,
                icon_color=COLORS["rule_strong"] if is_running else COLORS["text_sub"],
                tooltip=get_string("tooltip_cookies"),
                disabled=is_running,
                style=ICON_STYLE,
                on_click=lambda _, n=name: on_cookies(n),
            ),
        )
    return [
        *buttons,
        ft.IconButton(
            icon=ft.Icons.EDIT_OUTLINED,
            icon_size=19,
            icon_color=COLORS["text_sub"],
            tooltip=get_string("tooltip_edit"),
            style=ICON_STYLE,
            on_click=lambda _, n=name: on_edit(n),
        ),
        ft.IconButton(
            icon=ft.Icons.DELETE_OUTLINE,
            icon_size=19,
            icon_color=COLORS["rule_strong"] if is_running else COLORS["text_sub"],
            tooltip=get_string("tooltip_delete"),
            disabled=is_running or is_busy,
            style=DANGER_ICON_STYLE,
            on_click=lambda _, n=name: on_delete(n),
        ),
    ]
