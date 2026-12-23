"""Ask the person at the desktop. Only their press on "Allow once" is a yes."""

import html
import signal
import subprocess

import anyio
import anyio.to_thread

from . import ToolError

ALLOW = "allow-once"
ANSWER_SECONDS = 60


async def ask(question: str, detail: str) -> None:
    """Return if they allow it, this once. Anything else raises: no, closed, no answer, no way to ask.

    A notification and not a dialog: it never takes the focus, so no key meant for another program
    can answer it.
    """
    command = ["notify-send", "--app-name=kwcapture-mcp", "--icon=media-record", "--urgency=critical", "--wait"]
    # Titles come from other programs. The text of a notification may hold markup, and notify-send
    # expands backslashes in it, which could bring markup back.
    detail = html.escape(detail).replace("\\", "\\\\")
    command += [f"--action={ALLOW}=Allow once", "--action=deny=Don't allow", "--", question, detail]
    try:
        asking = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
        )
    except OSError as error:
        raise ToolError(f"can't ask the user for permission, so no: {error}") from error
    answer = ""
    with anyio.move_on_after(ANSWER_SECONDS) as waiting:
        # On an interrupt notify-send takes its notification down.
        answer, _ = await finished(asking, signal.SIGINT)
    if waiting.cancelled_caught:
        raise ToolError(f"the user didn't answer within {ANSWER_SECONDS} s, so no")
    if asking.returncode != 0 or answer.strip() != ALLOW:
        raise ToolError("the user didn't allow it. Don't ask again unless they say so")


async def finished(process: subprocess.Popen[str], stop: signal.Signals) -> tuple[str, str]:
    """What a process printed, once it ends. If the wait is cancelled, the process is told to stop."""
    try:
        return await anyio.to_thread.run_sync(process.communicate, abandon_on_cancel=True)
    except BaseException:
        process.send_signal(stop)
        raise
