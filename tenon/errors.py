"""Failures that are meant to be read.

Every error carries three things: what went wrong, where, and what to do about
it.  The `kind` is the first word of the report, so a user can grep for it.
"""

from __future__ import annotations


class TenonError(Exception):
    """Base class.  `str()` is the one-line message; `render()` is the report."""

    kind = "error"

    def __init__(self, message: str, hint: str = "", notes: list[str] | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.notes = list(notes or ())

    def render(self) -> str:
        lines = [f"{self.kind}: {self.message}"]
        for note in self.notes:
            lines.append(f"  {note}")
        if self.hint:
            lines.append(f"  hint: {self.hint}")
        return "\n".join(lines)


class BuildfileError(TenonError):
    """The build file does not say something the engine needs to know."""

    kind = "build file"


class GraphError(TenonError):
    """The targets do not form a graph the engine can walk."""

    kind = "graph"


class JournalError(TenonError):
    """The journal on disk is unreadable or from a newer version."""

    kind = "journal"


class UsageError(TenonError):
    """The command line asked for something that cannot be done."""

    kind = "usage"


class InternalError(TenonError):
    """A fact about this program turned out to be false.

    Nothing in the engine should raise this.  It exists so that a wrong
    assumption is loud instead of quiet -- a resolver that quietly does the
    wrong thing is worse than one that stops.
    """

    kind = "internal"


def at(source: str, line: int, message: str, hint: str = "") -> BuildfileError:
    """Build a build-file error that names the line it came from."""
    return BuildfileError(f"{source}:{line}: {message}", hint=hint)
