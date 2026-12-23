"""Record one window on KDE Plasma and turn the clip into pictures.

The functions in `record`, `clips` and `stills` do the work and raise `ToolError` when they can't.
`cli` is a thin layer over them, so that a server can be another.
"""


class ToolError(Exception):
    """Something the person running the tool can act on. The message is shown as it is."""
