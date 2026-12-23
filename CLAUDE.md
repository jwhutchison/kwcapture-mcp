# kwcapture-mcp

Records one window on KDE Plasma and turns the clip into stills and contact sheets. `README.md`
says how it's used, `docs/decisions.md` why it's built this way.

- **This repository is public.** No recordings, screenshots, private paths, or names from the
  projects it's used on. Tests make their own pictures. Push only when the user asks.
- The attribution to kwcapture and the warranty notice stay at the top of the README.
- `window.py` is the only module that touches kwcapture, and its guards stay: exact title, never
  the whole screen, no permission given as a side effect.
- `consent.py` stays: the server asks at every `record`, `list_windows` and `delete_clips`, no setting skips it, and
  `record` never gets a window argument. The notice about it, and that pictures go to an external service, stays at the
  top of the README.
- Read kwcapture's changes before moving its pinned commit.
- uv for everything, never pip. `uv run pytest`, and `uv run ruff format .` and
  `uv run ruff check .`, pass before a commit. Docs change in the same commit as the code.
- Work on a branch. Before a merge: a code review and the user's yes. Each merge to `main` raises
  the version in `pyproject.toml` by hand (`0.0.0aN`), runs `uv lock`, and is tagged `v0.0.0-alpha.N`.
- Commits carry the username `jwhutchison` and its GitHub noreply address, both set in the clone's
  own git config (a new clone needs them set again), and no links to Claude sessions.
