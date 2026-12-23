"""Pictures from a clip: single frames, and contact sheets."""

from bisect import bisect_left
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import ToolError, clips

SHEET_EDGE = 1568  # longest side of a sheet, in pixels: Claude can open it without it being shrunk
GAP = 4
MAX_STILLS = 500


@dataclass(frozen=True)
class Crop:
    """A part of the picture, each number a fraction of its width or height."""

    x: float
    y: float
    width: float
    height: float

    @classmethod
    def parse(cls, text: str) -> "Crop":
        try:
            parts = [float(part) for part in text.split(",")]
        except ValueError:
            parts = []
        return cls.of(parts)

    @classmethod
    def of(cls, parts: list[float]) -> "Crop":
        if len(parts) != 4:
            raise ToolError("a crop is X,Y,WIDTH,HEIGHT as fractions, such as 0.25,0.2,0.5,0.6")
        crop = cls(*parts)
        inside = crop.x >= 0 and crop.y >= 0 and crop.x + crop.width <= 1.0001 and crop.y + crop.height <= 1.0001
        if not (inside and crop.width > 0 and crop.height > 0):
            raise ToolError("the crop must lie inside the picture: fractions from 0 to 1")
        return crop

    def apply(self, image: Image.Image) -> Image.Image:
        left, top = round(self.x * image.width), round(self.y * image.height)
        right = max(left + 1, round((self.x + self.width) * image.width))
        bottom = max(top + 1, round((self.y + self.height) * image.height))
        return image.crop((left, top, right, bottom))


def pick(times: list[float], start: float, end: float | None, count: int | None, every: float | None) -> list[int]:
    """Which frames to take: `count` spread evenly from start to end, or one `every` so many seconds.

    Each is the frame nearest the wanted time, and none is taken twice.
    """
    end = times[-1] if end is None else min(end, times[-1])
    if start < 0 or start > end:
        raise ToolError(f"nothing between {start:g} s and {end:g} s: the clip is {times[-1]:.2f} s long")
    if every is not None:
        if every <= 0:
            raise ToolError("the time between frames must be above zero")
        steps = int((end - start) / every + 1e-6) + 1
        if steps > MAX_STILLS:
            raise ToolError(f"that would be {steps} pictures; {MAX_STILLS} is the most at once")
        wanted = [start + every * step for step in range(steps)]
    else:
        if count is None or not 1 <= count <= MAX_STILLS:
            raise ToolError(f"ask for 1 to {MAX_STILLS} frames")
        wanted = [start + (end - start) * step / max(count - 1, 1) for step in range(count)]
    return sorted({_nearest(times, moment) for moment in wanted})


def _nearest(times: list[float], moment: float) -> int:
    after = min(bisect_left(times, moment), len(times) - 1)
    before = max(after - 1, 0)
    return before if moment - times[before] <= times[after] - moment else after


def layout(count: int, width: int, height: int, columns: int | None, edge: int = SHEET_EDGE) -> tuple[int, int, int]:
    """Columns and the size of a cell: the largest cells that keep the sheet within `edge` both ways."""
    if columns is not None and columns < 1:
        raise ToolError("a sheet needs at least one column")
    best = (0, 0, 0)
    for across in [min(columns, count)] if columns else range(1, count + 1):
        down = -(-count // across)
        scale = min(
            (edge - GAP * (across - 1)) / (across * width),
            (edge - GAP * (down - 1)) / (down * height),
            1.0,
        )
        cell = (across, int(width * scale), int(height * scale))
        if cell[1] > best[1]:
            best = cell
    if max(best[1:]) < min(32, max(width, height)) or min(best[1:]) < 1:
        raise ToolError(f"{count} frames don't fit on one sheet; take fewer, or a shorter part")
    return best


def draw_sheet(images: list[Image.Image], times: list[float], columns: int | None = None) -> Image.Image:
    """The images in reading order, each with its time in the corner."""
    across, width, height = layout(len(images), *images[0].size, columns)
    down = -(-len(images) // across)
    sheet = Image.new("RGB", (across * (width + GAP) - GAP, down * (height + GAP) - GAP), "black")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=max(12, min(20, height // 10)))
    for index, (image, seconds) in enumerate(zip(images, times, strict=True)):
        left, top = index % across * (width + GAP), index // across * (height + GAP)
        sheet.paste(image.resize((width, height), Image.Resampling.LANCZOS), (left, top))
        label = f"{seconds:.3f}s"
        box = draw.textbbox((left + 4, top + 3), label, font=font)
        draw.rectangle((left, top, box[2] + 4, box[3] + 3), fill="black")
        draw.text((left + 4, top + 3), label, font=font, fill="white")
    return sheet


def _crop_name(crop: Crop | None) -> str:
    return "-crop-" + "-".join(f"{part:g}" for part in (crop.x, crop.y, crop.width, crop.height)) if crop else ""


def write_frames(clip: Path, out_dir: Path, times: list[float], indexes: list[int], crop: Crop | None) -> list[Path]:
    """One PNG a frame, named for its time, in a folder named for the clip."""
    folder = out_dir / f"{clip.stem}-frames{_crop_name(crop)}"
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for index, image in zip(indexes, clips.read_frames(clip, indexes), strict=True):
        path = folder / f"{times[index]:08.3f}s.png"
        (crop.apply(image) if crop else image).save(path)
        paths.append(path)
    return paths


def sheet(clip: Path, times: list[float], indexes: list[int], crop: Crop | None, columns: int | None) -> Image.Image:
    images = [crop.apply(image) if crop else image for image in clips.read_frames(clip, indexes)]
    return draw_sheet(images, [times[index] for index in indexes], columns)


def write_sheet(
    clip: Path, out_dir: Path, times: list[float], indexes: list[int], crop: Crop | None, columns: int | None
) -> Path:
    picture = sheet(clip, times, indexes, crop, columns)
    shown = [times[index] for index in indexes]
    out_dir.mkdir(parents=True, exist_ok=True)
    # The name says what's on it, so a second sheet of the same clip doesn't replace the first.
    name = f"{clip.stem}-sheet-{shown[0]:.3f}-{shown[-1]:.3f}s-{len(shown)}"
    if columns:
        name += f"-columns-{columns}"
    name += _crop_name(crop)
    path = out_dir / f"{name}.png"
    picture.save(path)
    return path
