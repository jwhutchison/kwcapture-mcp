# kwcapture-mcp

> # Built on [kwcapture](https://github.com/tjandrasg/kwcapture) by Tjandra Satria Gunawan
>
> **All of the screen capture here is kwcapture's work**, used under its
> [MIT licence](https://github.com/tjandrasg/kwcapture/blob/main/LICENSE). This project only
> records its frames to a file and cuts pictures from them. It isn't made or endorsed by
> kwcapture's author: report problems with this tool here, not there.

> # ⚠️ NO WARRANTY. USE AT YOUR OWN RISK.
>
> **This software is provided "as is", without warranty of any kind, express or implied.** The
> authors aren't liable for any claim, damage or other liability that comes from using it. See
> [LICENSE](LICENSE).
>
> **It lets a program on your computer capture your screen without asking.** Read
> [What you're allowing](#what-youre-allowing) before you install it.

> # 🔴 CLAUDE CAN SEE WHAT YOU RECORD
>
> **Everything in a clip goes to Claude when it looks at one: passwords, messages, names, all of
> it.** Claude can open any clip in the clips folder without asking, whoever recorded it. **Never
> point this at a password manager, a bank, a mail program or a whole browser,** and delete clips
> you wouldn't show a stranger.
>
> **Yes, that means your pictures leave your computer.** It should go without saying, but: use this
> MCP server with an online model, and every sheet and frame it looks at **is sent to an external
> service**, Anthropic's in Claude's case, and is kept or not by that service's rules. The same goes
> for window titles. Nothing here can call them back.
>
> **Deleting a clip doesn't delete the pictures already taken from it.** They stay in the
> conversation, and Claude Code also saves its own copies on your disk with its transcripts, under
> `~/.claude` or wherever its settings are. Delete those yourself.
>
> Letting Claude start a recording or list your windows is **off** until you turn it on, and then
> **it asks you on your desktop every single time**. Read [What Claude may do](#what-claude-may-do)
> before you turn it on.

Records one window on KDE Plasma (Wayland), and turns the clip into stills or a contact sheet
that a person, or Claude, can look at. One command starts and stops a recording, so it can go on
a key. An MCP server gives Claude the pictures directly.

## What you're allowing

KWin, Plasma's compositor, lets a program take screenshots only if a `.desktop` file says it may.
`kwcapture-mcp authorise` writes that file for kwcapture's helper. From then on:

- **The helper can capture any window, or the whole screen, without asking,** and any program
  running as you can call it. (A program running as you could also write such a file for itself.)
- This tool only ever asks it for the one window you name. If no window has that exact title,
  or more than one has, it stops with a message.
- A recording holds whatever that window shows, passwords included.
- The helper and this tool have no network code of their own. The MCP server talks only over its
  standard input and output, and opens no port. The program it talks to does the sending: pictures
  and titles go on to the model, online or not.

`kwcapture-mcp revoke` takes the permission back.

## Install

You need KDE Plasma 6 on Wayland, [uv](https://docs.astral.sh/uv/), a C compiler, `pkg-config`,
and the headers of libsystemd and wayland-client (on Arch: `base-devel systemd wayland`). For
Claude's questions, `notify-send` (`libnotify`).

```sh
git clone https://github.com/jwhutchison/kwcapture-mcp.git
cd kwcapture-mcp
uv sync
.venv/bin/kwcapture-mcp authorise
```

kwcapture is compiled from one pinned commit, never taken as a prebuilt wheel. The permission
goes with the helper's path, so authorise again if you move the folder.

## Record

Copy the settings, and put your window's title in them. `windows` lists the titles.

```sh
mkdir -p ~/.config/kwcapture-mcp
cp config.example.toml ~/.config/kwcapture-mcp/config.toml
.venv/bin/kwcapture-mcp windows
```

Then put it on the key from the settings, Meta+Alt+Print (Super+Alt+PrntSc) unless you change it:

```sh
.venv/bin/kwcapture-mcp bind
```

The key starts a recording, and pressed again it stops it. It works in any program, and that
program no longer sees it. After changing `key`, run `bind` again; the other settings count from
the next recording. `unbind` gives the key back. Without a key, `kwcapture-mcp toggle` does the
same as pressing it. `kwcapture-mcp record` only starts one, and leaves one that's running alone.

Plasma's on-screen display says when a recording starts and stops, without taking the focus.

Clips are H.264 in Matroska, and every frame keeps the time it was drawn. A recording also ends,
and is kept, when the window closes, is minimised or changes size.

## Look

```sh
kwcapture-mcp sheet last                             # 12 frames of the newest clip on one picture
kwcapture-mcp sheet last --from 2 --to 3 --every 0.1
kwcapture-mcp sheet last --crop 0.25,0.2,0.5,0.7     # x, y, width, height as fractions
kwcapture-mcp frames last --count 5                  # single full-size pictures
```

Both print the paths they wrote. A sheet is at most 1568 pixels on its longer side, and every
frame on it has its time in the corner. For a pose or a quick move, take a short part and crop to
it: a few large frames say more than many small ones.

In place of `last`, give a clip's name, any video file, or a folder of numbered images (with
`--image-fps`, 30 unless you say). The folder should hold only that sequence.

## Claude (MCP)

```sh
claude mcp add kwcapture -- "$PWD/.venv/bin/kwcapture-mcp" serve
```

| Tool | What it gives | Asks you |
| --- | --- | --- |
| `list_clips` | names, lengths, times and sizes of the newest 20 clips | no |
| `sheet` | a contact sheet of a clip, or of a part of it | no |
| `frames` | up to 4 single frames | no |
| `delete_clips` | deletes the clips it names, and the pictures saved from them | **every time** |
| `record` | records the window in your settings, for so many seconds | **every time** |
| `list_windows` | the title of every open window | **every time** |

The last two are missing until you turn them on in the settings, with `allow_record = true` and
`allow_list_windows = true`. Restart the server after that. Turning one off counts at once.

### What Claude may do

- **It asks on your desktop,** with a Plasma notification that says what for. It isn't shown in
  Claude Code or on a phone, so away from the desktop the answer is no. Only pressing "Allow once"
  is a yes. No answer within a minute, closing it, or having no way to show it is a no. No setting
  skips the question, and it doesn't depend on Claude's own permission prompts, which can be set
  to approve by themselves.
- **It can't choose the window.** `record` takes a number of seconds, up to `max_seconds`, and
  nothing else. The question names the window. Your own settings are the only place to change it,
  so what you put in `window` is what matters.
- **You see it, and you can stop it.** The on-screen sign shows, and your key ends the recording.
  Interrupting or closing Claude ends it too. The clip is kept.
- **Window titles are private too:** they hold page titles, file names, and who you're talking to.
- **It can't delete unasked.** The question names every clip, up to 10, how many saved pictures go
  with them, and the space they take. What's deleted
  is gone, not in the wastebasket.
- It can't give itself the capture permission, change settings, or open or delete a clip outside the
  clips folder.

**What this doesn't stop:** a Claude that may run shell commands can run `kwcapture-mcp record` or
edit your settings there, as any program you run can. Those go by Claude's own permission
prompts, not by this question. If you let it run commands without asking, that's a way round.

Text in a recorded window reaches Claude as well, and could be written to mislead it.

## Limits

- KDE Plasma on Wayland only. No sound.
- The window's title has to match exactly, apart from spaces.
- Only ordinary windows: no panels, dialogs or popups.
- Up to a second of repeated frames can end a clip whose window was minimised.
- While a clip is being recorded its name ends in `.part`. A crash leaves that file behind.
  It also leaves the frame buffer, `$XDG_RUNTIME_DIR/kwcapture-*.shm`, in memory until you delete
  it or log out.

Measured on one machine (Ryzen 9 9900X, RTX 4090, Plasma 6.8.4), recording a 1920x1080 game
window at the default 60:

| | |
| --- | --- |
| Frames recorded | 58 a second, none dropped, longest gap 21 ms |
| The game, not limited | 199 frames a second alone, 186 while recording (0.4 ms a frame) |

## Development

```sh
uv run pytest
uv run ruff format . && uv run ruff check .
```

`docs/decisions.md` has the reasons behind the choices.

## Licence

[MIT](LICENSE). kwcapture is MIT too, © its author; it's installed as a dependency, and none of
its code is copied here.
