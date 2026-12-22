"""Distinguish native popup menus from page-rendered menus on a private display."""

import asyncio
import os
import re


async def native_popup(display: str | None) -> bool:
    if not display or not re.fullmatch(r":\d+", display) or not os.environ.get("XAUTHORITY"):
        return False

    async def query(tool, *args):
        process = await asyncio.create_subprocess_exec(
            f"/usr/bin/{tool}", "-display", display, *args,
            env={**os.environ, "LC_ALL": "C"},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            output, _ = await process.communicate()
            return output.decode(errors="replace")
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

    try:
        async with asyncio.timeout(1.5):
            # GTK keeps unmapped popup windows around after Esc.
            windows = await query("xwininfo", "-root", "-children")
            for line in windows.splitlines():
                match = re.match(r"\s+(0x[0-9a-f]+) .*?\s+(\d+)x(\d+)[+-]", line)
                if not match or min(int(match[2]), int(match[3])) < 16:
                    continue
                kind = await query("xprop", "-id", match[1], "_NET_WM_WINDOW_TYPE")
                if "_NET_WM_WINDOW_TYPE_POPUP_MENU" in kind:
                    info = await query("xwininfo", "-id", match[1], "-stats")
                    if "Map State: IsViewable" in info:
                        return True
    except (OSError, TimeoutError):
        return False
    return False
