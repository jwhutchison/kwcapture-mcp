"""The commands. Each one parses its arguments, calls a function and prints the result."""

import argparse
import dataclasses
import sys
from pathlib import Path

from . import ToolError, clips, config, record, shortcut, stills


def _recording_settings(args: argparse.Namespace) -> config.Config:
    changes = {
        "window": (args.window,) if args.window is not None else None,
        "max_seconds": args.max_seconds,
        "fps": args.fps,
    }
    settings = dataclasses.replace(
        config.load(), **{name: value for name, value in changes.items() if value is not None}
    )
    if settings.max_seconds <= 0 or settings.fps <= 0:
        raise ToolError("--max-seconds and --fps must be above zero")
    return settings


def _toggle(args: argparse.Namespace) -> None:
    try:
        # Before the settings are read: a mistake in them mustn't keep a recording going.
        result = None if record.stop_running() else record.toggle(_recording_settings(args))
    except (ToolError, OSError) as error:
        # Bound to a key there's no terminal to read.
        record.show_sign(f"Recording failed: {error}", "dialog-error")
        raise
    if result is None:
        print("stopping the recording")
        return
    _report(result)


def _record(args: argparse.Namespace) -> None:
    if args.with_parent:
        record.stop_with_parent()
    _report(record.start(_recording_settings(args)))


def _serve(args: argparse.Namespace) -> None:
    from . import server

    server.serve()


def _report(result: record.Result) -> None:
    rate = (result.frames - 1) / result.seconds if result.seconds else 0
    print(result.path)
    print(
        f"{result.frames} frames in {result.seconds:.2f} s ({rate:.1f} a second), {result.dropped} dropped; "
        f"ended: {result.why}",
        file=sys.stderr,
    )


def _windows(args: argparse.Namespace) -> None:
    from . import window

    for found in window.list_windows():
        print(f"{found.width}x{found.height}\t{found.app_id}\t{found.name.strip()}")


def _bind(args: argparse.Namespace) -> None:
    key = config.load().key
    shortcut.bind(key)
    print(f"{key} starts and stops a recording")


def _unbind(args: argparse.Namespace) -> None:
    shortcut.unbind()
    print("no key starts a recording now")


def _authorise(args: argparse.Namespace) -> None:
    from . import window

    print(f"wrote {window.authorise()}")


def _revoke(args: argparse.Namespace) -> None:
    from . import window

    removed = window.revoke()
    for path in removed:
        print(f"removed {path}")
    if not removed:
        print("nothing to remove: this copy had no permission")
    for path in window.permissions():
        print(f"another copy of kwcapture still has permission: {path}")


def _chosen(args: argparse.Namespace, settings: config.Config) -> tuple[Path, list[float], list[int]]:
    clip = clips.find(settings.clips_dir, args.clip)
    if args.image_fps <= 0:
        raise ToolError("--image-fps must be above zero")
    times = clips.frame_times(clip, args.image_fps)
    return clip, times, stills.pick(times, args.start, args.end, args.count, args.every)


def _frames(args: argparse.Namespace) -> None:
    settings = config.load()
    clip, times, indexes = _chosen(args, settings)
    for path in stills.write_frames(clip, args.out or settings.clips_dir, times, indexes, args.crop):
        print(path)


def _sheet(args: argparse.Namespace) -> None:
    settings = config.load()
    clip, times, indexes = _chosen(args, settings)
    print(stills.write_sheet(clip, args.out or settings.clips_dir, times, indexes, args.crop, args.columns))


def _crop(text: str) -> stills.Crop:
    try:
        return stills.Crop.parse(text)
    except ToolError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kwcapture-mcp", description="Record one window and look at the clip.")
    commands = parser.add_subparsers(required=True, metavar="command")

    recording = argparse.ArgumentParser(add_help=False)
    recording.add_argument("--window", help="its exact title (default: from the configuration)")
    recording.add_argument("--max-seconds", type=float, help="stop by itself after this long")
    recording.add_argument("--fps", type=int, help="frames a second to ask for")
    toggle = "start recording the window, or stop the recording that's running"
    commands.add_parser("toggle", parents=[recording], help=toggle).set_defaults(run=_toggle)
    start = "start recording the window, and never stop one that's running"
    only_start = commands.add_parser("record", parents=[recording], help=start)
    only_start.add_argument("--with-parent", action="store_true", help="stop when standard input closes")
    only_start.set_defaults(run=_record)

    commands.add_parser("serve", help="the MCP server, on stdin and stdout").set_defaults(run=_serve)

    commands.add_parser("windows", help="list window sizes, programs and titles").set_defaults(run=_windows)
    commands.add_parser("bind", help="put toggle on the configured key").set_defaults(run=_bind)
    commands.add_parser("unbind", help="take it off the key").set_defaults(run=_unbind)
    commands.add_parser("authorise", help="let the helper capture (once)").set_defaults(run=_authorise)
    commands.add_parser("revoke", help="take that back").set_defaults(run=_revoke)

    picking = argparse.ArgumentParser(add_help=False)
    picking.add_argument("clip", help="a path, a clip's name, a folder of numbered images, or `last`")
    picking.add_argument("--from", dest="start", type=float, default=0, metavar="SECONDS")
    picking.add_argument("--to", dest="end", type=float, metavar="SECONDS")
    amount = picking.add_mutually_exclusive_group()
    amount.add_argument("--count", type=int, default=12, help="this many, evenly spread (default 12)")
    amount.add_argument("--every", type=float, metavar="SECONDS", help="one each so many seconds")
    picking.add_argument("--crop", type=_crop, metavar="X,Y,W,H", help="only this part, as fractions of the picture")
    picking.add_argument("--image-fps", type=float, default=30, help="rate of a folder of images (default 30)")
    picking.add_argument("--out", type=Path, metavar="FOLDER", help="where to write (default: the clips folder)")

    commands.add_parser("frames", parents=[picking], help="write single frames").set_defaults(run=_frames)
    sheet = commands.add_parser("sheet", parents=[picking], help="write one picture with many frames on it")
    sheet.add_argument("--columns", type=int, help="default: whatever makes the frames largest")
    sheet.set_defaults(run=_sheet)
    return parser


def main() -> int:
    args = _parser().parse_args()
    try:
        args.run(args)
    except (ToolError, OSError) as error:
        print(f"kwcapture-mcp: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
