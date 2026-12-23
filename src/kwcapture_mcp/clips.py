"""Clips on disk: their names, the newest one, writing them and reading them back."""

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


def find(clips_dir: Path, name: str) -> Path:
    """A clip by path, by its name in the clips folder, or `last` for the newest."""
    if name == "last":
        clips = [path for path in clips_dir.glob(f"*{CLIP_SUFFIX}") if path.is_file()]
        if not clips:
            raise ToolError(f"no clips in {clips_dir}")
        return max(clips, key=lambda path: (path.stat().st_mtime_ns, path.name))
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
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = av.open(str(self.partial), "w", format="matroska")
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


def frame_times(clip: Path, image_fps: float = 30) -> list[float]:
    """Each frame's time in seconds, the first at zero, without decoding any."""
    if clip.is_dir():
        times = [index / image_fps for index in range(len(_image_files(clip)))]
    else:
        try:
            with av.open(str(clip)) as file:
                stream = file.streams.video[0]
                stamps = sorted(packet.pts for packet in file.demux(stream) if packet.pts is not None)
                times = [float((stamp - stamps[0]) * stream.time_base) for stamp in stamps]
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
    wanted = set(indexes)
    try:
        with av.open(str(clip)) as file:
            file.streams.video[0].codec_context.thread_type = "AUTO"
            for index, frame in enumerate(file.decode(video=0)):
                if index in wanted:
                    yield frame.to_image()
                if index >= indexes[-1]:
                    return
    except av.FFmpegError as error:
        raise ToolError(f"can't read {clip}: {error}") from error
