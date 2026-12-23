"""The server, through the SDK's own client. No screen, and nobody is asked: `notify-send` is a stand-in."""

import base64
import io
import os
import signal
import subprocess
import sys
from types import SimpleNamespace

import pytest
from mcp import Client
from PIL import Image
from test_tool import fake_window, write_clip

from kwcapture_mcp import ToolError, clips, config, consent, record, server, stills, window

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """Settings and a clips folder of its own, and a notification that's answered as told."""
    clips_dir = tmp_path / "clips"
    clips_dir.mkdir()
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setattr(window, "list_windows", lambda: [fake_window("Play"), fake_window("Bank")])

    def write(settings="", answer="deny", code=0):
        folder = tmp_path / "kwcapture-mcp"
        folder.mkdir(exist_ok=True)
        (folder / "config.toml").write_text(f'clips_dir = "{clips_dir}"\nwindow = "Play"\n{settings}')
        asked = tmp_path / "asked"
        script = tmp_path / "bin" / "notify-send"
        script.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{asked}"\necho "{answer}"\nexit {code}\n')
        script.chmod(0o755)
        return SimpleNamespace(clips=clips_dir, asked=asked)

    return write


async def call(name, **arguments):
    async with Client(server.build(config.load())) as client:
        return await client.call_tool(name, arguments)


def pictures(result):
    return [Image.open(io.BytesIO(base64.b64decode(part.data))) for part in result.content if part.type == "image"]


async def names():
    async with Client(server.build(config.load())) as client:
        return {tool.name for tool in (await client.list_tools()).tools}


async def test_desktop_tools_are_offered_only_when_allowed(setup):
    setup()
    assert await names() == {"list_clips", "sheet", "frames", "delete_clips"}
    setup("allow_record = true")
    assert await names() == {"list_clips", "sheet", "frames", "delete_clips", "record"}
    setup("allow_list_windows = true")
    assert await names() == {"list_clips", "sheet", "frames", "delete_clips", "list_windows"}


async def test_record_cannot_be_given_a_window(setup):
    setup("allow_record = true")
    async with Client(server.build(config.load())) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert set(tools["record"].input_schema["properties"]) == {"seconds"}
    assert not tools["record"].annotations.read_only_hint


async def test_clips_newest_first(setup):
    made = setup()
    for age, name in enumerate(["new.mkv", "old.mkv"]):
        os.utime(write_clip(made.clips / name, [0, 0.5]), (1000 - age, 1000 - age))
    (made.clips / "broken.mkv").write_text("no")
    os.utime(made.clips / "broken.mkv", (1, 1))
    lines = (await call("list_clips")).content[0].text.splitlines()
    assert [line.split("\t")[:2] for line in lines[:-1]] == [
        ["new.mkv", "0.5 s"],
        ["old.mkv", "0.5 s"],
        ["broken.mkv", "can't be read"],
    ]
    assert lines[-1].startswith("3 clips, ")


async def test_a_sheet_is_a_picture(setup):
    made = setup()
    write_clip(made.clips / "a.mkv", [0, 0.1, 0.2, 0.3])
    result = await call("sheet", clip="a", count=2, columns=2, crop=[0, 0, 0.5, 1])
    assert not result.is_error
    assert [picture.size for picture in pictures(result)] == [(32 * 2 + 4, 48)]
    assert list(made.clips.iterdir()) == [made.clips / "a.mkv"]


async def test_frames_are_pictures_small_enough_to_read(setup):
    made = setup()
    write_clip(made.clips / "a.mkv", [0, 0.1, 0.2], 2000, 1000)
    result = await call("frames", times=[0.2, 0])
    assert [picture.size for picture in pictures(result)] == [(1568, 784)] * 2
    assert [part.text for part in result.content if part.type == "text"][1:] == ["0.000 s", "0.200 s"]


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("sheet", {"clip": "../out"}, "no clip named"),
        ("sheet", {"clip": "../out.mkv"}, "no clip named"),
        ("sheet", {"clip": "link"}, "no clip named"),
        ("sheet", {"crop": [0, 0, 2, 1]}, "inside the picture"),
        ("sheet", {"crop": [0, 0]}, "a crop is"),
        ("sheet", {"start": 9}, "the clip is"),
        ("frames", {"times": []}, "1 to 4"),
        ("frames", {"times": [0] * 5}, "1 to 4"),
        ("frames", {"times": [9]}, "the clip is"),
    ],
)
async def test_mistakes_come_back_as_messages(setup, tool, arguments, message):
    made = setup()
    write_clip(made.clips / "a.mkv", [0, 0.1])
    outside = write_clip(made.clips.parent / "out.mkv", [0, 0.1])
    (made.clips / "link.mkv").symlink_to(outside)
    result = await call(tool, **arguments)
    assert result.is_error and message in result.content[0].text


async def test_a_full_path_is_refused(setup):
    made = setup()
    write_clip(made.clips / "a.mkv", [0, 0.1])
    outside = write_clip(made.clips.parent / "out.mkv", [0, 0.1])
    assert (await call("sheet", clip=str(outside))).is_error


# Asking


@pytest.mark.parametrize(("answer", "code"), [("deny", 0), ("", 0), ("0", 0), ("allow-once", 1), ("", 1)])
async def test_only_allow_once_is_a_yes(setup, answer, code):
    setup("allow_list_windows = true", answer, code)
    result = await call("list_windows")
    assert result.is_error and "didn't allow" in result.content[0].text
    assert "Bank" not in result.content[0].text


async def test_titles_are_listed_once_allowed(setup):
    made = setup("allow_list_windows = true", "allow-once")
    result = await call("list_windows")
    assert "Bank" in result.content[0].text
    assert made.asked.exists()


async def test_no_way_to_ask_is_a_no(setup, monkeypatch, tmp_path):
    setup()
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    with pytest.raises(ToolError, match="so no"):
        await consent.ask("?", "")


async def test_no_answer_is_a_no(setup, monkeypatch, tmp_path):
    setup()
    (tmp_path / "bin" / "notify-send").write_text("#!/bin/sh\nexec sleep 5\n")
    monkeypatch.setattr(consent, "ANSWER_SECONDS", 0.2)
    with pytest.raises(ToolError, match="didn't answer"):
        await consent.ask("?", "")


async def test_a_title_cannot_dress_up_the_question(setup):
    made = setup(answer="allow-once")
    await consent.ask("?", "<b>Fine</b>")
    assert "&lt;b&gt;" in made.asked.read_text()
    await consent.ask("?", r"C:\new \074b\076")
    assert r"C:\\new \\074b\\076" in made.asked.read_text()


async def test_a_refused_recording_never_starts(setup, monkeypatch):
    made = setup("allow_record = true")
    monkeypatch.setattr(sys, "executable", "/nonexistent")
    result = await call("record", seconds=5)
    assert result.is_error and "didn't allow" in result.content[0].text
    assert "Play" in made.asked.read_text()


async def test_an_allowed_recording_is_of_the_window_shown(setup, monkeypatch, tmp_path):
    setup("allow_record = true", "allow-once")
    recorder = tmp_path / "recorder"
    recorder.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/told"\necho /clips/a.mkv\n')
    recorder.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(recorder))
    result = await call("record", seconds=5)
    assert result.content[0].text.startswith("a.mkv")
    told = (tmp_path / "told").read_text().splitlines()
    assert told == ["-P", "-m", "kwcapture_mcp.cli", "record", "--with-parent", "--window=Play", "--max-seconds=5.0"]


@pytest.mark.parametrize("seconds", [0, -1, 61, "NaN"])
async def test_a_recording_has_a_limit(setup, seconds):
    made = setup("allow_record = true", "allow-once")
    assert (await call("record", seconds=seconds)).is_error
    assert not made.asked.exists()


async def test_a_running_recording_is_left_alone(setup):
    made = setup("allow_record = true", "allow-once")
    lock = record.Lock(record._lock_path())
    assert lock.take()
    try:
        result = await call("record", seconds=5)
        with pytest.raises(record.AlreadyRunning):
            record.start(config.load())
    finally:
        lock.release()
    assert "already running" in result.content[0].text
    assert not made.asked.exists()


async def test_looking_for_a_recording_leaves_no_id_to_signal(setup, tmp_path):
    setup()
    path = tmp_path / "kwcapture-mcp.lock"
    assert not record.is_running()
    path.write_text("999999")  # left by a recorder that was killed
    assert not record.is_running()
    assert path.read_text() == "999999"
    lock = record.Lock(path)
    assert lock.take() and record.is_running()
    lock.release()
    assert not record.is_running()


def test_the_recorder_stops_when_its_parent_is_gone():
    code = "import time; from kwcapture_mcp import record; record.stop_with_parent(); time.sleep(20)"
    child = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE)
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            child.wait(0.7)
        child.stdin.close()
        assert child.wait(5) == -signal.SIGTERM
    finally:
        child.kill()


async def test_permission_taken_back_counts_at_once(setup):
    made = setup("allow_record = true", "allow-once")
    async with Client(server.build(config.load())) as client:
        setup("allow_record = false", "allow-once")
        assert (await client.call_tool("record", {"seconds": 5})).is_error
    assert not made.asked.exists()


# Deleting


def names_in(folder):
    return {str(path.relative_to(folder)) for path in folder.rglob("*")}


async def test_deleting_takes_the_clip_and_its_pictures_and_nothing_else(setup):
    made = setup(answer="allow-once")
    for name in ("a", "a-2", "[a]"):
        clip = write_clip(made.clips / f"{name}.mkv", [0, 0.1])
        stills.write_sheet(clip, made.clips, [0, 0.1], [0, 1], None, None)
        stills.write_frames(clip, made.clips, [0, 0.1], [0, 1], None)
    (made.clips / "a-notes.txt").write_text("mine")
    (made.clips / "a-frames" / "mine.png").write_text("mine")
    (made.clips / "a-sheet-mine.png").write_text("mine")
    other = write_clip(made.clips / "a-frames-test.mkv", [0, 0.1])
    stills.write_frames(other, made.clips, [0, 0.1], [0, 1], stills.Crop(0, 0, 0.5, 0.5))
    before = names_in(made.clips)
    result = await call("delete_clips", names=["a.mkv", "a"])
    assert not result.is_error and "deleted 1," in result.content[0].text
    gone = {"a.mkv", "a-sheet-0.000-0.100s-2.png", "a-frames/0000.000s.png", "a-frames/0000.100s.png"}
    assert before - names_in(made.clips) == gone
    assert "a.mkv" in made.asked.read_text() and "With 3 pictures" in made.asked.read_text()

    await call("delete_clips", names=["[a]", "a-2", "a-frames-test"])
    assert names_in(made.clips) == {"a-notes.txt", "a-sheet-mine.png", "a-frames", "a-frames/mine.png"}


async def test_every_name_the_tool_gives_a_picture_is_known(setup):
    made = setup(answer="allow-once")
    clip = write_clip(made.clips / "a.mkv", [0, 0.1])
    for crop in (None, stills.Crop(0, 0.00001, 0.5, 0.333333)):
        for columns in (None, 2):
            stills.write_sheet(clip, made.clips, [0, 0.1], [0, 1], crop, columns)
        stills.write_frames(clip, made.clips, [0, 0.1], [0, 1], crop)
    await call("delete_clips", names=["a"])
    assert names_in(made.clips) == set()


async def test_deleting_in_a_linked_folder_named_like_stills(setup, tmp_path):
    made = setup(answer="allow-once")
    real, link = tmp_path / "x-frames", tmp_path / "link"
    real.mkdir()
    link.symlink_to(real)
    settings = tmp_path / "kwcapture-mcp" / "config.toml"
    settings.write_text(settings.read_text().replace(str(made.clips), str(link)))
    clip = write_clip(link / "a.mkv", [0, 0.1])
    stills.write_sheet(clip, link, [0, 0.1], [0, 1], None, None)
    assert not (await call("delete_clips", names=["a"])).is_error
    assert list(real.iterdir()) == []


def test_deleting_what_is_already_gone(tmp_path):
    clip = write_clip(tmp_path / "a.mkv", [0, 0.1])
    clips.delete(clip, [tmp_path / "a-frames" / "0000.000s.png"])
    assert not clip.exists()


async def test_nothing_is_deleted_without_a_yes(setup):
    made = setup(answer="deny")
    write_clip(made.clips / "a.mkv", [0, 0.1])
    assert (await call("delete_clips", names=["a"])).is_error
    assert names_in(made.clips) == {"a.mkv"}


@pytest.mark.parametrize("names", [[], ["last"], ["a", "nope"], ["../out"], ["*"], ["a"] * 11])
async def test_a_bad_list_deletes_nothing_and_asks_nothing(setup, names):
    made = setup(answer="allow-once")
    write_clip(made.clips / "a.mkv", [0, 0.1])
    write_clip(made.clips.parent / "out.mkv", [0, 0.1])
    assert (await call("delete_clips", names=names)).is_error
    assert names_in(made.clips) == {"a.mkv"} and not made.asked.exists()
    assert (made.clips.parent / "out.mkv").exists()
