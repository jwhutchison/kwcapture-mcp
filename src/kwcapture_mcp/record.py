"""Start and stop a recording. One at a time, whichever process started it."""

import fcntl
import os
import queue
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import ToolError, clips, window
from .config import Config

QUEUED_FRAMES = 30  # about 250 MB at 1920x1080, if the encoder falls behind
MINIMISED_CHECK_SECONDS = 1.0
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)  # HUP: its terminal was closed


class AlreadyRunning(ToolError):
    pass


@dataclass(frozen=True)
class Result:
    path: Path
    frames: int
    seconds: float
    dropped: int
    why: str


def show_sign(text: str, icon: str = "media-record") -> None:
    """Plasma's on-screen display, the one the volume keys use: it never takes the focus."""
    call = ["busctl", "--user", "call", "org.kde.plasmashell", "/org/kde/osdService", "org.kde.osdService", "showText"]
    try:
        subprocess.run([*call, "ss", icon, text], capture_output=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        pass  # a recording without its sign is better than none


def _lock_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        raise ToolError("XDG_RUNTIME_DIR isn't set")
    return Path(runtime) / "kwcapture-mcp.lock"


class Lock:
    """Held for as long as a recording runs, with the recorder's process id in it.

    The kernel lets go of it if the recorder dies, so a crash can't block the next recording.
    """

    def __init__(self, path: Path):
        self._file = open(path, "a+")  # noqa: SIM115 - held open on purpose

    def take(self) -> bool:
        try:
            fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        self._write(str(os.getpid()))
        return True

    def holder(self) -> int | None:
        self._file.seek(0)
        text = self._file.read().strip()
        return int(text) if text.isdigit() else None

    def release(self) -> None:
        # Emptied first: a stale id could by now be another program's.
        self._write("")
        self._file.close()

    def close(self) -> None:
        self._file.close()

    def _write(self, text: str) -> None:
        self._file.seek(0)
        self._file.truncate()
        self._file.write(text)
        self._file.flush()


def stop_running() -> bool:
    """Tell the recording that's running to stop. False if there is none."""
    lock = Lock(_lock_path())
    if lock.take():
        lock.release()
        return False
    holder = lock.holder()
    lock.close()
    if holder is None:
        raise ToolError("a recording is just starting or stopping; try again")
    os.kill(holder, signal.SIGTERM)
    return True


def is_running() -> bool:
    """Only a look. It never puts this process's id in the lock, where the key would find it and signal it."""
    try:
        with open(_lock_path()) as file:
            if not file.read().strip():
                return False
            # An id is left behind by a recorder that was killed; the kernel has let go of its lock.
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return False
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True


def stop_with_parent() -> None:
    """End the recording when standard input closes, which it does however the parent dies."""

    def wait() -> None:
        while os.read(0, 1024):
            pass
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=wait, daemon=True).start()


def toggle(config: Config, sign: Callable[[str], None] = show_sign) -> Result | None:
    """Record until told to stop, or, if a recording is running, tell it to stop (None)."""
    try:
        return start(config, sign)
    except AlreadyRunning:
        stop_running()
        return None


def start(config: Config, sign: Callable[[str], None] = show_sign) -> Result:
    """Record until told to stop. A recording that's already running is left alone."""
    lock = Lock(_lock_path())
    if not lock.take():
        lock.close()
        raise AlreadyRunning("a recording is already running; it was left alone")

    stop = threading.Event()
    previous = {number: signal.signal(number, lambda *_: stop.set()) for number in STOP_SIGNALS}
    try:
        target = window.pick(window.list_windows(), config.window)
        path = clips.new_path(config.clips_dir, target.name, datetime.now())
        result = record(
            window.frames(target, config.fps),
            path,
            config,
            stop,
            lambda: window.is_minimised(target),
            lambda: sign("Recording"),
        )
        sign(f"Recorded {result.seconds:.1f} s, {result.why}")
        return result
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        lock.release()


def record(
    source: Iterator[window.Frame],
    path: Path,
    config: Config,
    stop: threading.Event,
    minimised: Callable[[], bool] = lambda: False,
    started: Callable[[], None] = lambda: None,
) -> Result:
    """Write frames from the source until something ends it. What was recorded is always kept.

    Encoding has its own thread: a slow frame there mustn't delay taking the next one.
    """
    pending: queue.Queue[window.Frame | None] = queue.Queue(QUEUED_FRAMES)
    failure: list[Exception] = []
    ended: list[str] = []
    finished = threading.Event()

    first = next(source, None)
    if first is None:
        raise ToolError("the window gave no frames")
    shape = first.pixels.shape
    writer = clips.Writer(path, shape[1], shape[0], config.fps)

    def encode() -> None:
        while (frame := pending.get()) is not None:
            if failure:
                continue  # keep emptying the queue, so the other side never waits on it
            try:
                writer.add(frame.seconds, frame.pixels)
            except Exception as error:
                failure.append(error)

    def watch() -> None:
        # KWin repeats a minimised window's last frame for ever, and nothing in the frames shows it.
        while not finished.wait(MINIMISED_CHECK_SECONDS):
            try:
                if minimised():
                    ended.append("the window was minimised")
                    return
            except ToolError:
                pass  # the capture itself notices a window that's gone

    encoder = threading.Thread(target=encode)
    watcher = threading.Thread(target=watch, daemon=True)
    encoder.start()
    watcher.start()
    dropped = 0
    why = "stopped"
    deadline = time.monotonic() + config.max_seconds
    try:
        pending.put(first)
        threading.Thread(target=started, daemon=True).start()
        while True:
            if stop.is_set():
                break
            if ended:
                why = ended[0]
                break
            if failure:
                break
            if time.monotonic() >= deadline:
                why = f"the {config.max_seconds:g} s limit"
                break
            try:
                frame = next(source)
            except StopIteration:
                why = "the window gave no more frames"
                break
            except ToolError as error:
                why = str(error)
                break
            if frame.pixels.shape != shape:
                why = "the window changed size"
                break
            try:
                pending.put_nowait(frame)
            except queue.Full:
                dropped += 1
    finally:
        finished.set()
        pending.put(None)
        encoder.join()
        close = getattr(source, "close", None)
        if close:
            close()
        try:
            writer.close()
        except Exception as error:
            failure.append(error)
    if failure:
        raise ToolError(f"writing the clip failed ({failure[0]}); what there is of it: {writer.partial}") from failure[
            0
        ]
    return Result(path, writer.count, writer.seconds, dropped, why)
