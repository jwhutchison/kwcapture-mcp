"""Clips on disk: their names, the newest one, writing them and reading them back."""

import contextlib
import re
from collections.abc import Iterator
from datetime import datetime
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image

from . import ToolError

CLIP_SUFFIX = ".mkv"
PARTIAL_SUFFIX = ".part"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}
TIME_BASE = Fraction(1, 1000)  # Matroska's own


def new_path(clips_dir: Path, window: str, now: datetime) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", window.lower()).strip("-")[:40].strip("-") or "window"
    stem = f"{now:%Y%m%d-%H%M%S}-{slug}"
    path = clips_dir / f"{stem}{CLIP_SUFFIX}"
    number = 2
    while path.exists():
        path = clips_dir / f"{stem}-{number}{CLIP_SUFFIX}"
        number += 1
    return path


def in_folder(clips_dir: Path) -> list[Path]:
    """The finished clips in the clips folder itself, newest first. No links: they can lead elsewhere."""
    found = [path for path in clips_dir.glob(f"*{CLIP_SUFFIX}") if path.is_file() and not path.is_symlink()]
    return sorted(found, key=lambda path: (path.stat().st_mtime_ns, path.name), reverse=True)


def named(clips_dir: Path, name: str) -> Path:
    """A clip in the clips folder and nowhere else, by name, or `last` for the newest."""
    found = in_folder(clips_dir)
    if not found:
        raise ToolError(f"no clips in {clips_dir}")
    if name == "last":
        return found[0]
    for path in found:
        if name in (path.name, path.stem):
            return path
    raise ToolError(f"no clip named {name!r}")


# The names stills.py gives its pictures. Anything named otherwise isn't this tool's to delete.
_CROP = r"(-crop(-[0-9.e-]+){4})?"
_SHEET = re.compile(r"-sheet-[0-9.]+-[0-9.]+s-[0-9]+(-columns-[0-9]+)?" + _CROP + r"\.png")
_STILLS = re.compile(r"-frames" + _CROP)
_STILL = re.compile(r"[0-9]+\.[0-9]{3}s\.png")


def pictures_of(clip: Path) -> list[Path]:
    """The pictures this tool made of the clip and left beside it."""
    found = []
    for path in clip.parent.iterdir():
        if not path.name.startswith(clip.stem) or path.is_symlink():
            continue
        rest = path.name.removeprefix(clip.stem)
        if path.is_file() and _SHEET.fullmatch(rest):
            found.append(path)
        elif path.is_dir() and _STILLS.fullmatch(rest):
            found += [still for still in path.iterdir() if still.is_file() and _STILL.fullmatch(still.name)]
    return sorted(found)


def delete(clip: Path, pictures: list[Path]) -> None:
    """Delete the clip and these pictures of it, and the folders of stills that leaves empty."""
    for path in (*pictures, clip):
        path.unlink(missing_ok=True)
    for folder in {path.parent for path in pictures} - {clip.parent}:
        with contextlib.suppress(OSError):  # not empty, or already gone
            folder.rmdir()


def find(clips_dir: Path, name: str) -> Path:
    """A clip by path, by its name in the clips folder, or `last` for the newest."""
    if name == "last":
        return named(clips_dir, name)
    for path in (Path(name).expanduser(), clips_dir / name, clips_dir / f"{name}{CLIP_SUFFIX}"):
        if path.exists():
            return path
    raise ToolError(f"no clip {name!r}, here or in {clips_dir}")


class Writer:
    """An H.264 video in which every frame keeps its own time.

    It has a temporary name until it's closed, so `last` never finds half a clip.
    """

    def __init__(self, path: Path, width: int, height: int, fps: int):
        self.path = path
        self.partial = path.with_name(path.name + PARTIAL_SUFFIX)
        self.count = 0
        self._start: float | None = None
        self._last_pts = -1
        # The common pixel format halves the colour planes, so the sides have to be even.
        self._width, self._height = width // 2 * 2, height // 2 * 2
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._file = av.open(str(self.partial), "w", format="matroska")
        except (av.FFmpegError, OSError) as error:
            raise ToolError(f"can't write to {path.parent}: {error}") from error
        self._stream = self._file.add_stream("libx264", rate=fps)
        codec = self._stream.codec_context
        codec.width, codec.height = self._width, self._height
        codec.pix_fmt = "yuv420p"
        codec.options = {"preset": "veryfast", "crf": "18"}
        self._stream.time_base = codec.time_base = TIME_BASE

    @property
    def seconds(self) -> float:
        return max(self._last_pts, 0) / 1000

    def add(self, seconds: float, pixels: np.ndarray) -> None:
        if self._start is None:
            self._start = seconds
        pts = max(round((seconds - self._start) * 1000), self._last_pts + 1)
        pixels = np.ascontiguousarray(pixels[: self._height, : self._width])
        frame = av.VideoFrame.from_ndarray(pixels, format="bgra")
        frame.pts, frame.time_base = pts, TIME_BASE
        self._file.mux(self._stream.encode(frame))
        self._last_pts = pts
        self.count += 1

    def close(self) -> None:
        """Finish the file. With no frames in it there is no clip."""
        try:
            if self.count:
                self._file.mux(self._stream.encode(None))
        finally:
            self._file.close()
        if self.count:
            self.partial.replace(self.path)
        else:
            self.partial.unlink(missing_ok=True)


def _image_files(folder: Path) -> list[Path]:
    files = [path for path in folder.iterdir() if path.suffix.lower() in IMAGE_SUFFIXES]
    # By number, since frame 100 comes after frame 99 even when the names aren't padded.
    return sorted(files, key=lambda path: [int(part) for part in re.findall(r"\d+", path.stem)] or [-1])


def _stamps(file: av.container.InputContainer) -> list[int]:
    """The frames' own times, in the file's units."""
    stamps = {packet.pts for packet in file.demux(file.streams.video[0]) if packet.pts is not None}
    return sorted(stamps)


def frame_times(clip: Path, image_fps: float = 30) -> list[float]:
    """Each frame's time in seconds, the first at zero, without decoding any."""
    if clip.is_dir():
        times = [index / image_fps for index in range(len(_image_files(clip)))]
    else:
        try:
            with av.open(str(clip)) as file:
                stamps = _stamps(file)
                times = [float((stamp - stamps[0]) * file.streams.video[0].time_base) for stamp in stamps]
        except (av.FFmpegError, IndexError) as error:
            raise ToolError(f"{clip} isn't a video this can read: {error}") from error
    if not times:
        raise ToolError(f"{clip} has no frames")
    return times


def read_frames(clip: Path, indexes: list[int]) -> Iterator[Image.Image]:
    """The frames at these places in `frame_times`, which must be in order."""
    if clip.is_dir():
        files = _image_files(clip)
        for index in indexes:
            with Image.open(files[index]) as image:
                yield image.convert("RGB")
        return
    try:
        with av.open(str(clip)) as file:
            stamps = _stamps(file)
        # By time and not by position: a damaged file has frames that can't be decoded.
        wanted = [stamps[index] for index in indexes]
        with av.open(str(clip)) as file:
            file.streams.video[0].codec_context.thread_type = "AUTO"
            for frame in file.decode(video=0):
                if frame.pts == wanted[0]:
                    yield frame.to_image()
                    wanted.pop(0)
                    if not wanted:
                        return
                elif frame.pts is not None and frame.pts > wanted[0]:
                    break
    except av.FFmpegError as error:
        raise ToolError(f"can't read {clip}: {error}") from error
    raise ToolError(f"{clip} is damaged: a frame can't be read. An earlier --to may work")
