# Decisions

**kwcapture, built from a pinned commit.** It was the quickest way found to take one window's
frames on Plasma. Its helper can see the whole screen, so its source was read before use, and
`pyproject.toml` pins the commit that was read and refuses prebuilt wheels. Before moving the
pin, read what changed in `kwcapture/`, `setup.py` and `pyproject.toml`.

**The guards are in `window.py`,** the only module that imports kwcapture:

- Titles are matched exactly here, and kwcapture gets the window's handle. Left to itself it
  settles for a title that contains the name, such as a browser tab.
- No handle, no capture. Given no window, kwcapture captures the active screen.
- The helper is always the one built with the package. kwcapture would also take one from
  `$KWCAPTURE_BIN` or `~/.cache`, or compile one on first use.
- Permission is given by one command, never as a side effect of recording.
- Nothing runs without `XDG_RUNTIME_DIR`: frames would go through the shared `/tmp`.
- Windows are listed without kwcapture's fuller method, which loads a script into KWin. (The
  helper still does that once, itself, when a capture starts.)

**No automatic restarts.** kwcapture can restart its helper and go on. Here any failure ends the
clip and keeps it: a clip with a hole in it is worse than a short one.

**PyAV writes the clips.** Frames don't come at an even rate, and piping raw frames to the
`ffmpeg` command would lose their times. PyAV takes a time for each frame, and reads clips back
with the same times. Matroska, because a file cut short still plays.

**One process, a lock and a signal.** The first `toggle` stays and records; the second finds the
lock held and sends the first a SIGTERM. No service to install. The kernel drops the lock if the
recorder dies.

**The key belongs to Plasma.** `bind` registers a command shortcut, as System Settings would, so
no program of ours has to listen for keys. It refuses a key that something else in Plasma has.
The default sits beside the screenshot keys, where programs rarely have shortcuts of their own.
With Alt held, Print may arrive as SysRq, so both are bound.

**The sign is Plasma's on-screen display,** the one the volume keys use. It never takes the
focus, and it isn't part of the recorded window.

**Sheets are 1568 pixels at most,** on the assumption that Claude can take a picture of that size
without it being shrunk.

**Functions first.** `record`, `clips` and `stills` do the work and raise `ToolError`; `cli.py`
only parses and prints. `server.py` is a second thin layer.

**What Claude may do is narrower than the commands.** The fear is a model that records a password
manager, by mistake or because some text told it to.

- `record` and `list_windows` are off by default, and ask at every call (`consent.py`).
- The question is the server's own, on the desktop. A client's permission prompt can be set to
  approve by itself, and an MCP elicitation can be answered by the client.
- A notification and not a dialog: it doesn't take the focus, so an Enter meant for another program
  can't be a yes. Critical, so it doesn't expire and shows in Do Not Disturb.
- `record` has no window argument. The question shows the title that will be recorded, and the
  recorder is given that title.
- The server recording in its own process would mean the key kills the server, so it starts
  `kwcapture-mcp record`. That command never stops a recording, so a call can't end the user's own.
- The recorder watches a pipe from the server and stops when it closes, so it can't outlive a server
  that crashed or was killed.
- Clips are matched against a listing of the folder, never joined into a path.

**Clips are deleted only by name and with a yes.** A long session fills the disk at about a
megabyte a second, so Claude can offer to clear up. It asks once for a whole list, 10 at most so
that the question names them all. `last` isn't taken, since a newer clip may have come. No
wastebasket: that would free nothing. No clearing by age or size either, which would take clips
the user means to keep.

**The server sends JPEG.** The same sheet as PNG can be several megabytes.
