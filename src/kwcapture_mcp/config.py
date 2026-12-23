"""Settings, from `$XDG_CONFIG_HOME/kwcapture-mcp/config.toml`."""

import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from . import ToolError, shortcut


@dataclass(frozen=True)
class Config:
    """What the file may set. Every setting has a default except the window."""

    key: str = "Meta+Alt+Print"
    window: tuple[str, ...] = ()  # titles; the first that is open gets recorded
    clips_dir: Path = Path("~/Videos/kwcapture-mcp")
    max_seconds: float = 60.0
    fps: int = 60
    # For the MCP server. With these on, it still asks at every call.
    allow_record: bool = False
    allow_list_windows: bool = False


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / "kwcapture-mcp" / "config.toml"


def load(path: Path | None = None) -> Config:
    path = path or config_path()
    try:
        values = tomllib.loads(path.read_text())
    except FileNotFoundError:
        values = {}
    except (OSError, ValueError) as error:
        raise ToolError(f"can't read {path}: {error}") from error

    unknown = values.keys() - {field.name for field in fields(Config)}
    if unknown:
        raise ToolError(f"{path}: unknown setting {', '.join(sorted(unknown))}")
    if not isinstance(values.get("clips_dir", ""), str):
        raise ToolError(f"{path}: clips_dir must be text")
    titles = values.get("window", [])
    titles = [titles] if isinstance(titles, str) else titles
    if not isinstance(titles, list) or not all(isinstance(title, str) for title in titles):
        raise ToolError(f"{path}: window must be a title or a list of titles")
    values["window"] = tuple(titles)
    for name in ("max_seconds", "fps"):
        value = values.get(name, 1)
        if isinstance(value, bool) or not isinstance(value, int | float) or not value > 0:
            raise ToolError(f"{path}: {name} must be a number above zero")
    if not isinstance(values.get("fps", 1), int):
        raise ToolError(f"{path}: fps must be a whole number")

    for name in ("allow_record", "allow_list_windows"):
        if not isinstance(values.get(name, False), bool):
            raise ToolError(f"{path}: {name} must be true or false")

    if "key" in values:
        if not isinstance(values["key"], str):
            raise ToolError(f"{path}: key must be text")
        try:
            shortcut.key_code(values["key"])
        except ToolError as error:
            raise ToolError(f"{path}: key: {error}") from error

    values["clips_dir"] = Path(values.get("clips_dir", Config.clips_dir)).expanduser()
    if not values["clips_dir"].is_absolute():
        raise ToolError(f"{path}: clips_dir must be a full path")
    return Config(**values)
