"""The only module that touches kwcapture: finding one window, and taking frames of it.

kwcapture's helper can see the whole screen, so the guards live here (docs/decisions.md).
"""

import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import kwcapture
import numpy as np
from kwcapture import _desktop, _native

from . import ToolError

RING_SLOTS = 8
REQUESTS_IN_FLIGHT = 3


@dataclass(frozen=True)
class Frame:
    seconds: float  # on the monotonic clock, when KWin had drawn it
    pixels: np.ndarray  # height x width x BGRA, a private copy


def helper() -> str:
    """The helper built with the package: never one from $KWCAPTURE_BIN or a cache."""
    if not os.environ.get("XDG_RUNTIME_DIR"):
        raise ToolError("XDG_RUNTIME_DIR isn't set; without it frames would go through the shared /tmp")
    path = _native.prebuilt_path()
    if not path.is_file():
        raise ToolError(f"kwcapture's helper wasn't built ({path}); see the README, Install")
    return str(path)


def authorise() -> Path:
    return kwcapture.install_desktop_file(helper(), with_icons=False)


def revoke() -> list[Path]:
    """Take back this helper's permission, and no other's."""
    removed = _desktop.uninstall(_desktop.desktop_path(helper()))
    _desktop.refresh_kde_service_cache()
    return removed


def list_windows() -> list[kwcapture.Window]:
    """Ordinary application windows. Doesn't load a script into KWin or ask which has focus."""
    try:
        return kwcapture.list_windows(helper(), mark_active=False, all_types=False)
    except kwcapture.CaptureError as error:
        raise ToolError(str(error)) from error


def pick(windows: list[kwcapture.Window], titles: tuple[str, ...]) -> kwcapture.Window:
    """The one window with exactly one of these titles.

    kwcapture would settle for a title that only contains the name: a browser tab, say.
    """
    # Spacing is the one thing that may differ: some titles are padded, which can't be seen in a list.
    wanted = {_spaced(title) for title in titles} - {""}
    if not wanted:
        raise ToolError("no window named: pass --window or set `window` in the configuration")
    shown = " or ".join(repr(title) for title in sorted(wanted))
    found = [window for window in windows if _spaced(window.name) in wanted]
    if not found:
        raise ToolError(f"no window is titled {shown} (`kwcapture-mcp windows` lists the titles)")
    if len(found) > 1:
        raise ToolError(f"{len(found)} windows are titled {shown}; close all but one")
    if not found[0].id:
        raise ToolError(f"KWin gave no handle for {shown}")
    if found[0].minimized:
        raise ToolError(f"{shown} is minimised, so there is nothing new to record")
    return found[0]


def _spaced(title: str) -> str:
    return " ".join(title.split())


def is_minimised(window: kwcapture.Window) -> bool:
    return any(other.id == window.id and other.minimized for other in list_windows())


def frames(window: kwcapture.Window, fps: int) -> Iterator[Frame]:
    """Frames of the window until the caller stops or the window goes away (a ToolError)."""
    if not _desktop.is_installed(helper()):
        raise ToolError("KWin hasn't been told to allow this yet: run `kwcapture-mcp authorise` once")
    if not window.id:
        raise ToolError("no window handle")  # without one kwcapture would take the active screen
    try:
        with kwcapture.Capture(
            window=window,
            binary=helper(),
            allow_build=False,
            install_desktop=False,
            auto_restart=False,
            fps=fps,
            slots=RING_SLOTS,
            depth=REQUESTS_IN_FLIGHT,
        ) as capture:
            if capture.target != "window":
                raise ToolError(f"kwcapture is capturing a {capture.target}, not a window")
            last = 0
            while True:
                before = capture.stats()
                if before["seq"] == last:
                    capture.grab()  # waits for the next one
                    continue
                pixels = capture.latest(copy=True)
                after = capture.stats()
                if before["seq"] != after["seq"]:
                    continue  # a newer frame came in between, and the time would be the wrong one's
                last = after["seq"]
                published = time.monotonic() - after["age_ms"] / 1000
                yield Frame(published - (after["total_ms"] - after["grab_ms"]) / 1000, pixels)
    except (kwcapture.CaptureError, TimeoutError) as error:
        raise ToolError(f"the window closed, or KWin stopped giving frames ({error})") from error
