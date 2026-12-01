"""What would happen, said before it happens.

Two questions get answered here.  ``plan`` is "if I ran a build now, which
targets would it run, and why".  ``impact`` is "this file, which targets care
about it, and how far does the worry spread".
"""

from __future__ import annotations

from dataclasses import dataclass

from .engine import Engine, Status
from .graph import Graph


@dataclass
class Impact:
    """One target that (transitively) reads a path, and how far away it is."""

    target: str
    depth: int


def impact(graph: Graph, path: str) -> list[Impact]:
    """Every target that would have to be considered if `path` changed.

    A target is included when it reads the path, or reads something that does,
    and so on.  Depth 0 means the path is the target itself.
    """
    reverse = graph.dependents()
    found: dict[str, int] = {}
    queue: list[tuple[str, int]] = []

    if path in graph.buildfile.rules:
        queue.append((path, 0))
    else:
        for target, sources in graph.sources.items():
            if path in sources:
                queue.append((target, 1))

    while queue:
        target, depth = queue.pop(0)
        if target in found and found[target] <= depth:
            continue
        found[target] = depth
        for parent in reverse.get(target, ()):
            queue.append((parent, depth + 1))

    return [Impact(target, found[target]) for target in _in_graph_order(graph, found)]


def _in_graph_order(graph: Graph, wanted: dict[str, int]) -> list[str]:
    return [target for target in graph.buildfile.rules if target in wanted]


def render_plan(statuses: list[Status], ink) -> str:
    """The list of targets and what each one is going to do."""
    if not statuses:
        return "nothing to do: the build file names no targets"

    width = max(len(status.target) for status in statuses)
    going = [s for s in statuses if _kind(s) == "dirty"]
    maybe = [s for s in statuses if _kind(s) == "maybe"]
    clean = len(statuses) - len(going) - len(maybe)

    lines: list[str] = []
    for status in statuses:
        kind = _kind(status)
        if kind == "clean":
            lines.append(f"  {ink.dim('up to date'.ljust(10))}  {status.target.ljust(width)}".rstrip())
            continue
        label = "will build" if kind == "dirty" else "may build"
        tint = ink.yellow if kind == "dirty" else ink.cyan
        lines.append(
            f"  {tint(label.ljust(10))}  {status.target.ljust(width)}  "
            f"{ink.dim(str(status.reason))}".rstrip()
        )

    count = len(statuses)
    summary = f"{count} target{'s' if count != 1 else ''}: {len(going)} to build"
    if maybe:
        summary += f", {len(maybe)} may follow"
    summary += f", {clean} up to date"
    lines.append("")
    lines.append("  " + summary)
    if maybe:
        lines.append(
            ink.dim(
                "  a target that rebuilds to identical bytes stops the wave; the ones that\n"
                "  may follow are only reached if their input comes out different"
            )
        )
    return "\n".join(lines)


def _kind(status: Status) -> str:
    if status.clean:
        return "clean"
    if status.reason is not None and status.reason.code == "contingent":
        return "maybe"
    return "dirty"


def verdicts(engine: Engine, targets: list[str]) -> dict[str, Status]:
    """The forecast for these targets, keyed by name.

    Going through the forecast rather than asking each target on its own is
    what lets a downstream target answer "may build" instead of claiming it
    knows it will.
    """
    return {state.target: state for state in engine.forecast(tuple(targets))}


def render_impact(graph: Graph, path: str, impacts: list[Impact], engine: Engine, ink) -> str:
    """The chain from a file outwards, with each target's verdict."""
    if not impacts:
        return f"nothing reads {path}"

    states = verdicts(engine, [item.target for item in impacts])
    width = max(len(item.target) for item in impacts)
    lines: list[str] = []

    if path in graph.buildfile.rules:
        others = len(impacts) - 1
        lines.append(f"{path} is a target; {_count(others, 'target')} {_verb(others)} on it")
    else:
        direct = sum(1 for item in impacts if item.depth == 1)
        lines.append(
            f"{path} is read by {_count(direct, 'target')} directly, {len(impacts)} in all"
        )
    lines.append("")

    for item in impacts:
        status = states[item.target]
        indent = "  " * item.depth
        verdict = {"clean": "up to date", "dirty": "will build", "maybe": "may build"}[_kind(status)]
        tint = ink.dim if status.clean else (ink.cyan if _kind(status) == "maybe" else ink.yellow)
        why = "" if status.clean else ink.dim(f"  {status.reason}")
        lines.append(f"{indent}{item.target.ljust(width)}  {tint(verdict)}{why}")

    return "\n".join(lines)


def _count(number: int, word: str) -> str:
    return f"{number} {word}" if number == 1 else f"{number} {word}s"


def _verb(number: int) -> str:
    return "depends" if number == 1 else "depend"
