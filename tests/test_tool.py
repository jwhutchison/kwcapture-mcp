"""What can be tested without a screen. Every picture is made here."""

import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from kwcapture_mcp import ToolError, cli, clips, config, record, shortcut, stills, window


def picture(shade: int, width: int = 64, height: int = 48) -> np.ndarray:
    return np.full((height, width, 4), shade, np.uint8)


def write_clip(path, times, width=64, height=48):
    writer = clips.Writer(path, width, height, 60)
    for index, seconds in enumerate(times):
        writer.add(seconds, picture(index * 20, width, height))
    writer.close()
    return path


# Picking frames


def test_count_spreads_evenly_and_includes_both_ends():
    times = [index / 10 for index in range(11)]
    assert stills.pick(times, 0, None, 3, None) == [0, 5, 10]
    assert stills.pick(times, 0.2, 0.6, 2, None) == [2, 6]


def test_every_uses_real_times_when_frames_are_uneven():
    assert stills.pick([0, 0.1, 0.5, 0.52, 1.0], 0, None, None, 0.5) == [0, 2, 4]


def test_no_frame_is_taken_twice():
    assert stills.pick([0, 0.1], 0, None, 12, None) == [0, 1]


@pytest.mark.parametrize(
    ("start", "end", "count", "every"),
    [(5, None, 3, None), (0.5, 0.2, 3, None), (0, None, 0, None), (0, None, None, 0), (0, None, None, 0.0001)],
)
def test_impossible_choices_are_refused(start, end, count, every):
    with pytest.raises(ToolError):
        stills.pick([0, 0.5, 1], start, end, count, every)


# Sheets


@pytest.mark.parametrize("count", [1, 2, 5, 12, 30])
@pytest.mark.parametrize("size", [(1920, 1080), (600, 1000)])
def test_a_sheet_stays_within_its_edge(count, size):
    across, width, height = stills.layout(count, *size, None)
    down = -(-count // across)
    assert across * (width + stills.GAP) - stills.GAP <= stills.SHEET_EDGE
    assert down * (height + stills.GAP) - stills.GAP <= stills.SHEET_EDGE
    assert width / height == pytest.approx(size[0] / size[1], rel=0.03)


def test_small_frames_are_not_blown_up():
    assert stills.layout(1, 100, 50, None) == (1, 100, 50)


def test_too_many_frames_are_refused():
    with pytest.raises(ToolError):
        stills.layout(5000, 1920, 1080, None)


def test_frames_are_drawn_in_reading_order():
    images = [Image.new("RGB", (200, 100), (shade, shade, shade)) for shade in (50, 100, 150, 200)]
    sheet = stills.draw_sheet(images, [0, 1, 2, 3], columns=2)
    centres = [(150, 80), (354, 80), (150, 184), (354, 184)]
    assert [sheet.getpixel(centre)[0] for centre in centres] == [50, 100, 150, 200]


def test_crop():
    assert stills.Crop.parse("0.5,0,0.5,1").apply(Image.new("RGB", (100, 40))).size == (50, 40)
    for bad in ("1,2", "a,b,c,d", "0.6,0,0.5,1", "0,0,0,1", "-0.1,0,0.5,1", "nan,0,1,1"):
        with pytest.raises(ToolError):
            stills.Crop.parse(bad)


# Clips


def test_a_clip_keeps_each_frames_time(tmp_path):
    clip = write_clip(tmp_path / "a.mkv", [100.0, 100.016, 100.5, 101.25])
    assert clips.frame_times(clip) == pytest.approx([0, 0.016, 0.5, 1.25], abs=0.001)
    shades = [image.getpixel((30, 20))[0] for image in clips.read_frames(clip, [1, 3])]
    assert shades == pytest.approx([20, 60], abs=4)


def test_many_frames_come_back_in_order(tmp_path):
    clip = write_clip(tmp_path / "a.mkv", [index / 60 for index in range(12)])
    shades = [image.getpixel((30, 20))[0] for image in clips.read_frames(clip, list(range(12)))]
    assert shades == pytest.approx([index * 20 for index in range(12)], abs=4)


def test_odd_sizes_lose_a_row_and_a_column(tmp_path):
    clip = write_clip(tmp_path / "a.mkv", [0, 1], 65, 49)
    assert next(clips.read_frames(clip, [0])).size == (64, 48)


def test_an_empty_clip_leaves_nothing(tmp_path):
    write_clip(tmp_path / "a.mkv", [])
    assert list(tmp_path.iterdir()) == []


def test_last_ignores_unfinished_clips(tmp_path):
    with pytest.raises(ToolError):
        clips.find(tmp_path, "last")
    clip = write_clip(tmp_path / "a.mkv", [0, 1])
    (tmp_path / "b.mkv.part").touch()
    assert clips.find(tmp_path, "last") == clip == clips.find(tmp_path, "a")
    with pytest.raises(ToolError):
        clips.find(tmp_path, "missing")


def test_names(tmp_path):
    now = datetime(2026, 1, 2, 3, 4, 5)
    path = clips.new_path(tmp_path, "My/Window: ../x", now)
    assert path == tmp_path / "20260102-030405-my-window-x.mkv"
    path.touch()
    assert clips.new_path(tmp_path, "My/Window: ../x", now).name == "20260102-030405-my-window-x-2.mkv"


def test_a_folder_of_images_is_a_clip(tmp_path):
    for index in (0, 9, 10, 100):
        Image.new("RGB", (40, 30), (index, 0, 0)).save(tmp_path / f"Frame{index}.png")
    assert clips.frame_times(tmp_path, 10) == [0, 0.1, 0.2, 0.3]
    assert [image.getpixel((0, 0))[0] for image in clips.read_frames(tmp_path, [1, 2, 3])] == [9, 10, 100]


def test_something_else_is_not_a_clip(tmp_path):
    (tmp_path / "a.mkv").write_text("not a video")
    with pytest.raises(ToolError):
        clips.frame_times(tmp_path / "a.mkv")


def test_stills_are_written_where_asked(tmp_path):
    clip = write_clip(tmp_path / "a.mkv", [0, 0.5, 1])
    times = clips.frame_times(clip)
    out = tmp_path / "out"
    names = [path.name for path in stills.write_frames(clip, out, times, [0, 2], None)]
    assert names == ["0000.000s.png", "0001.000s.png"]
    whole = stills.write_sheet(clip, out, times, [0, 1, 2], None, None)
    part = stills.write_sheet(clip, out, times, [0, 1, 2], stills.Crop(0, 0, 0.5, 0.5), None)
    assert whole != part and whole.is_file() and part.is_file()


# Choosing the window


def fake_window(name, id="{1}", minimized=False):
    return SimpleNamespace(width=64, height=48, app_id="app", name=name, id=id, minimized=minimized)


def test_only_an_exact_title_matches():
    windows = [fake_window("Play - Browser"), fake_window("Play ", "{2}"), fake_window("play", "{3}")]
    assert window.pick(windows, ("Play",)).id == "{2}"


def test_the_first_title_that_is_open_wins():
    preview = fake_window("Play  Preview", "{2}")
    assert window.pick([preview], ("Play", "Play Preview")).id == "{2}"
    assert window.pick([preview, fake_window("Play")], ("Play", "Play Preview")).id == "{1}"
    with pytest.raises(ToolError):
        window.pick([preview, preview, fake_window("Play")], ("Play Preview", "Play"))
    with pytest.raises(ToolError):
        window.pick([preview], ())


@pytest.mark.parametrize(
    ("windows", "name"),
    [
        ([fake_window("Play - Browser")], "Play"),
        ([fake_window("")], ""),
        ([fake_window("")], "  "),
        ([fake_window("Play"), fake_window("Play", "{2}")], "Play"),
        ([fake_window("Play", minimized=True)], "Play"),
        ([fake_window("Play", id="")], "Play"),
    ],
)
def test_anything_else_is_refused(windows, name):
    with pytest.raises(ToolError):
        window.pick(windows, (name,))


def test_without_a_handle_nothing_is_captured(monkeypatch):
    monkeypatch.setattr(window, "helper", lambda: "/nowhere")
    monkeypatch.setattr(window._desktop, "is_installed", lambda path: True)
    monkeypatch.setattr(window.kwcapture, "Capture", lambda **_: pytest.fail("captured"))
    with pytest.raises(ToolError):
        next(window.frames(fake_window("Play", id=""), 60))


# Recording


def source(count, size=(64, 48), then=None):
    for index in range(count):
        yield window.Frame(index / 60, picture(index % 200, *size))
    if then:
        yield from then()


def test_a_recording_is_kept_when_the_window_goes(tmp_path):
    def gone():
        raise ToolError("gone")
        yield

    result = record.record(source(5, then=gone), tmp_path / "a.mkv", config.Config(), threading.Event())
    assert (result.frames, result.why) == (5, "gone")
    assert len(clips.frame_times(result.path)) == 5


def test_a_recording_ends_when_the_window_changes_size(tmp_path):
    frames = source(3, then=lambda: source(3, (80, 48)))
    result = record.record(frames, tmp_path / "a.mkv", config.Config(), threading.Event())
    assert (result.frames, result.why) == (3, "the window changed size")


def endless():
    pause = threading.Event()
    index = 0
    while True:
        yield window.Frame(index / 100, picture(index % 200))
        index += 1
        pause.wait(0.01)


def test_a_recording_stops_by_itself(tmp_path):
    result = record.record(endless(), tmp_path / "a.mkv", config.Config(max_seconds=0.2), threading.Event())
    assert result.why == "the 0.2 s limit" and result.path.is_file()


def test_a_recording_stops_when_told(tmp_path):
    stop = threading.Event()
    threading.Timer(0.1, stop.set).start()
    assert record.record(endless(), tmp_path / "a.mkv", config.Config(), stop).why == "stopped"


def test_a_recording_stops_when_minimised(tmp_path, monkeypatch):
    monkeypatch.setattr(record, "MINIMISED_CHECK_SECONDS", 0.05)
    result = record.record(endless(), tmp_path / "a.mkv", config.Config(), threading.Event(), lambda: True)
    assert result.why == "the window was minimised"


def test_only_one_recording_at_a_time(tmp_path):
    first, second = record.Lock(tmp_path / "lock"), record.Lock(tmp_path / "lock")
    assert first.take() and not second.take()
    assert second.holder() == record.os.getpid()
    first.release()
    assert second.holder() is None and second.take()


# Settings


def test_settings(tmp_path):
    path = tmp_path / "config.toml"
    assert config.load(path).max_seconds == 60
    path.write_text('window = "Play"\nclips_dir = "~/clips"\nfps = 30\n')
    loaded = config.load(path)
    assert (loaded.window, loaded.fps, loaded.clips_dir.is_absolute()) == (("Play",), 30, True)
    path.write_text('window = ["Play", "Other"]')
    assert config.load(path).window == ("Play", "Other")


@pytest.mark.parametrize(
    "text",
    [
        "colour = 1",
        "fps = 0",
        'fps = "60"',
        "fps = true",
        "window = 3",
        "window = [3]",
        "key = 9",
        "key = 'Q'",
        "clips_dir = 'x'",
        "=",
    ],
)
def test_bad_settings_are_refused(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text)
    with pytest.raises(ToolError):
        config.load(path)


def test_the_example_says_what_the_defaults_are():
    example = config.load(Path(__file__).parent.parent / "config.example.toml")
    assert replace(example, window=()) == config.load(Path("/nowhere"))


# The key


def test_keys():
    assert shortcut.key_code("F9") == 0x01000038
    assert shortcut.key_code("ctrl + Alt+r") == 0x0C000052
    assert shortcut.key_code("Meta+Print") == 0x11000009
    assert shortcut.key_codes("Super+Alt+PrntSc") == shortcut.key_codes("Meta+Alt+Print") == [0x19000009, 0x1900000A]
    assert shortcut.key_codes("Meta+Print") == [0x11000009]


@pytest.mark.parametrize("text", ["", "F0", "F36", "R", "Shift+R", "Ctrl+", "Hyper+F9", "Ctrl+Ctrl+R", "F9+F10"])
def test_other_keys_are_refused(text):
    with pytest.raises(ToolError):
        shortcut.key_code(text)


def test_the_command_is_quoted():
    assert 'Exec="/a b/100%%/x" toggle\n' in shortcut.desktop_entry(Path("/a b/100%/x"))


# Found by review


def test_a_damaged_clip_is_refused_with_a_message(tmp_path):
    noise = np.random.default_rng(1)
    writer = clips.Writer(tmp_path / "a.mkv", 320, 240, 60)
    for index in range(30):
        writer.add(index / 60, noise.integers(0, 255, (240, 320, 4), np.uint8))
    writer.close()
    cut = tmp_path / "cut.mkv"
    cut.write_bytes(writer.path.read_bytes()[: writer.path.stat().st_size // 2])
    times = clips.frame_times(cut)
    assert 1 < len(times) < 30
    assert len(list(clips.read_frames(cut, [0]))) == 1
    try:
        assert len(list(clips.read_frames(cut, list(range(len(times)))))) == len(times)
    except ToolError as error:
        assert "damaged" in str(error)


def test_a_clip_that_cannot_be_written_is_reported(tmp_path, monkeypatch):
    (tmp_path / "file").touch()
    with pytest.raises(ToolError):
        clips.Writer(tmp_path / "file" / "a.mkv", 64, 48, 60)

    def full(self):
        raise OSError("disk full")

    monkeypatch.setattr(clips.Writer, "close", full)
    with pytest.raises(ToolError, match="disk full"):
        record.record(source(3), tmp_path / "a.mkv", config.Config(), threading.Event())


def test_a_mistake_in_the_settings_does_not_keep_a_recording_going(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(record.os, "kill", lambda *call: told.append(call))
    monkeypatch.setattr(config, "load", lambda: pytest.fail("read the settings"))
    monkeypatch.setattr("sys.argv", ["kwcapture-mcp", "toggle"])
    told = []
    lock = record.Lock(tmp_path / "kwcapture-mcp.lock")
    assert lock.take()
    assert cli.main() == 0
    assert told == [(record.os.getpid(), record.signal.SIGTERM)]


def test_a_failure_to_list_windows_is_reported(monkeypatch):
    def slow(*_, **__):
        raise window.subprocess.TimeoutExpired("helper", 30)

    monkeypatch.setattr(window, "helper", lambda: "/nowhere")
    monkeypatch.setattr(window.kwcapture, "list_windows", slow)
    with pytest.raises(ToolError):
        window.list_windows()


def test_frames_that_keep_changing_are_still_handed_over(monkeypatch):
    class Racing:
        target = "window"
        seq = 0

        def __init__(self, **_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def stats(self):
            self.seq += 1
            return {"seq": self.seq, "age_ms": 0, "total_ms": 2, "grab_ms": 1}

        def latest(self, copy):
            return picture(1)

    monkeypatch.setattr(window, "helper", lambda: "/nowhere")
    monkeypatch.setattr(window._desktop, "is_installed", lambda path: True)
    monkeypatch.setattr(window.kwcapture, "Capture", Racing)
    assert next(window.frames(fake_window("Play"), 60)).pixels.shape == (48, 64, 4)


def test_revoking_needs_no_helper_and_clears_what_a_move_left(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.setattr(window._desktop, "refresh_kde_service_cache", lambda: True)
    monkeypatch.setattr(window._native, "prebuilt_path", lambda: tmp_path / "gone")
    folder = window._desktop.applications_dir()
    folder.mkdir()
    old = folder / f"{window._desktop.PREFIX}-old.desktop"
    old.write_text(f"Exec={tmp_path}/moved\n")
    other = folder / f"{window._desktop.PREFIX}-other.desktop"
    other.write_text("Exec=/bin/sh\n")
    assert window.revoke() == [old]
    assert window.permissions() == [other]


def test_pictures_do_not_replace_each_other(tmp_path):
    clip = write_clip(tmp_path / "a.mkv", [0, 0.001, 1])
    times, crop = clips.frame_times(clip), stills.Crop(0, 0, 0.5, 0.5)
    assert not set(stills.write_frames(clip, tmp_path, times, [0], None)) & set(
        stills.write_frames(clip, tmp_path, times, [0], crop)
    )
    sheets = [
        stills.write_sheet(clip, tmp_path, times, indexes, part, columns)
        for indexes, part, columns in [
            ([0, 2], None, None),
            ([1, 2], None, None),
            ([0, 2], None, 1),
            ([0, 2], crop, None),
        ]
    ]
    assert len(set(sheets)) == 4


def test_a_thin_strip_fits():
    assert stills.layout(1, 1920, 22, None)[1] == stills.SHEET_EDGE


def test_a_key_that_is_saved_but_dead_is_not_called_bound(tmp_path, monkeypatch):
    live = []
    key = "Meta+Alt+Print"
    holders = [["_launch", "", "", shortcut.LABEL]]
    answers = {
        "globalShortcutsByKey": lambda: [holders],
        "shortcutKeys": lambda: [[[[code, 0, 0, 0]] for code in reversed(shortcut.key_codes(key))]],
        "getComponent": lambda: ["/component/x"],
        "isActive": lambda: [bool(live)],
    }
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(shortcut, "_refresh", lambda: None)
    monkeypatch.setattr(shortcut.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(shortcut, "_call", lambda method, *_, **__: answers.get(method, list)())
    with pytest.raises(ToolError, match="switch it on"):
        shortcut.bind(key)
    live.append(True)
    shortcut.bind(key)
    holders.append(["_launch", "", "", "Another"])
    with pytest.raises(ToolError, match="Another"):
        shortcut.bind(key)
