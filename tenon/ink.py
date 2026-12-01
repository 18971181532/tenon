"""Colour, applied at the edges and nowhere else.

Reports are built as plain strings.  Colour is a thin layer put on top when the
output is going to a terminal, so a transcript captured to a file is the same
bytes on every machine.
"""

from __future__ import annotations

import os
import sys

OFF = "\033[0m"


class Ink:
    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"\033[{code}m{text}{OFF}"

    def dim(self, text: str) -> str:
        return self._wrap("2", text)

    def bold(self, text: str) -> str:
        return self._wrap("1", text)

    def red(self, text: str) -> str:
        return self._wrap("31", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def cyan(self, text: str) -> str:
        return self._wrap("36", text)


def chooser(choice: str, stream=None) -> Ink:
    """Turn ``auto`` / ``always`` / ``never`` into an :class:`Ink`."""
    stream = stream or sys.stdout
    if choice == "always":
        return Ink(True)
    if choice == "never":
        return Ink(False)
    if os.environ.get("NO_COLOR"):
        return Ink(False)
    try:
        return Ink(bool(stream.isatty()))
    except (AttributeError, ValueError):
        return Ink(False)
