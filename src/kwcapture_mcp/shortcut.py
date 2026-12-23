"""Put `toggle` on a key, as System Settings does for a command shortcut.

Plasma's shortcut service starts the command itself, so the key works in any program and nothing
has to run in between.
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import ToolError

DESKTOP_FILE = "io.github.jwhutchison.kwcapture-mcp.desktop"
LABEL = "Record a window"
ACTION = [DESKTOP_FILE, "_launch", LABEL, LABEL]

# Qt's numbers for keys, which the service speaks.
MODIFIERS = {"shift": 0x02000000, "ctrl": 0x04000000, "alt": 0x08000000, "meta": 0x10000000}
NAMED_KEYS = {
    "pause": 0x01000008,
    "print": 0x01000009,
    "home": 0x01000010,
    "end": 0x01000011,
    "insert": 0x01000006,
    "delete": 0x01000007,
    "pageup": 0x01000016,
    "pagedown": 0x01000017,
    "scrolllock": 0x01000026,
}
ALIASES = {
    "super": "meta",
    "win": "meta",
    "control": "ctrl",
    "prntsc": "print",
    "prtsc": "print",
    "printscreen": "print",
}
SYSRQ = 0x0100000A
F1 = 0x01000030

# Flags of setShortcutKeys: make the key live now, and take the one given, not the one saved before.
SET_PRESENT = 0x2
NO_AUTOLOADING = 0x4


def key_code(text: str) -> int:
    """`F9`, `Meta+F9` or `Ctrl+Alt+R` as Qt's number."""
    *modifiers, key = [ALIASES.get(name, name) for name in (part.strip().lower() for part in text.split("+"))]
    code = 0
    for name in modifiers:
        if name not in MODIFIERS or code & MODIFIERS[name]:
            raise ToolError(
                f"{text!r} isn't a key: before the last + go any of Ctrl, Alt, Shift and Meta (or Super), once each"
            )
        code |= MODIFIERS[name]
    if match := re.fullmatch(r"f([1-9]|[12]\d|3[0-5])", key):
        return code | F1 + int(match[1]) - 1
    if key in NAMED_KEYS:
        return code | NAMED_KEYS[key]
    if re.fullmatch(r"[a-z0-9]", key):
        if not code & ~MODIFIERS["shift"]:
            raise ToolError(f"{text!r} would stop you typing it: add Ctrl, Alt or Meta")
        return code | ord(key.upper())
    raise ToolError(f"{text!r} isn't a key this knows: use F1 to F35, a letter, a digit or {', '.join(NAMED_KEYS)}")


def key_codes(text: str) -> list[int]:
    """Every number the key may arrive as: with Alt held, Print is also the old SysRq key."""
    code = key_code(text)
    if code & MODIFIERS["alt"] and code & 0x01FFFFFF == NAMED_KEYS["print"]:
        return [code, code - NAMED_KEYS["print"] + SYSRQ]
    return [code]


def _call(
    method: str, signature: str, *args: str, path: str = "/kglobalaccel", interface: str = "org.kde.KGlobalAccel"
) -> list:
    command = ["busctl", "--user", "--json=short", "call", "org.kde.kglobalaccel", path, interface, method]
    try:
        done = subprocess.run(
            [*command, *([signature, *args] if signature else [])], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ToolError(f"can't reach Plasma's shortcut service: {error}") from error
    if done.returncode:
        raise ToolError(f"Plasma's shortcut service refused {method}: {done.stderr.strip()}")
    return json.loads(done.stdout)["data"] if done.stdout.strip() else []


def _sequence(code: int) -> list[str]:
    return ["4", str(code), "0", "0", "0"]  # a Qt key sequence is always four keys long


def _action() -> list[str]:
    return [str(len(ACTION)), *ACTION]


def desktop_path() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
    return Path(base).expanduser() / "applications" / DESKTOP_FILE


def desktop_entry(program: Path) -> str:
    # The quoting rules for Exec: first the string's own escapes, then the desktop file's.
    quoted = re.sub(r'(["`$\\])', r"\\\1", str(program)).replace("\\", "\\\\").replace("%", "%%")
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={LABEL}\n"
        f'Exec="{quoted}" toggle\n'
        "NoDisplay=true\n"
        "StartupNotify=false\n"
        "X-KDE-GlobalAccel-CommandShortcut=true\n"
    )


def _refresh() -> None:
    try:
        subprocess.run(["kbuildsycoca6"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        raise ToolError(f"can't tell Plasma about the new command: {error}") from error


def bind(key: str) -> None:
    """Put `toggle` on this key in place of the one it had. A key that's taken is refused."""
    codes = key_codes(key)
    # Each is (action, its name, component, the component's name, ...). The last argument: this very key.
    holders = [
        found[3] for code in codes for found in _call("globalShortcutsByKey", "(ai)(i)", *_sequence(code), "0")[0]
    ]
    if others := [name for name in holders if name != LABEL]:
        raise ToolError(f"{key} is already a shortcut in Plasma, for {', '.join(others)}")
    program = Path(sys.prefix) / "bin" / "kwcapture-mcp"
    if not program.is_file():
        raise ToolError(f"{program} isn't there to be started")
    path = desktop_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(desktop_entry(program))
    _refresh()
    _call("doRegister", "as", *_action())
    # Not setForeignShortcutKeys: that saves the key and lists it, but leaves it dead until the next login.
    flags = str(SET_PRESENT | NO_AUTOLOADING)
    sequences = [part for code in codes for part in _sequence(code)]
    _call("setShortcutKeys", "asa(ai)u", *_action(), str(len(codes)), *sequences, flags)
    for _ in range(20):
        if set(bound()) == set(codes) and is_live():
            return
        time.sleep(0.1)
    raise ToolError(f"Plasma saved {key} but didn't switch it on; logging out and in may help")


def bound() -> list[int]:
    """The numbers of the key it's on now."""
    return [sequence[0][0] for sequence in _call("shortcutKeys", "as", *_action())[0]]


def is_live() -> bool:
    """Whether pressing the key does anything. A key can be saved and listed without that."""
    component = _call("getComponent", "s", DESKTOP_FILE)[0]
    return _call("isActive", "", path=component, interface="org.kde.kglobalaccel.Component")[0]


def unbind() -> None:
    _call("unregister", "ss", DESKTOP_FILE, "_launch")
    desktop_path().unlink(missing_ok=True)
    _refresh()
