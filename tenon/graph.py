"""The shape of a build.

A build file is a set of statements; a build is a graph.  Turning one into the
other is where two of the three ways a build can be impossible get caught: a
name that nothing produces, and a loop that produces itself.  (The third,
running a command that fails, is only knowable at run time.)
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from .buildfile import Buildfile
from .errors import GraphError, InternalError


@dataclass
class Graph:
    """Targets, what they need, and the order in which that can happen."""

    buildfile: Buildfile
    root: str
    edges: dict[str, tuple[str, ...]]
    sources: dict[str, tuple[str, ...]]

    @property
    def targets(self) -> tuple[str, ...]:
        """Every target, in the order the build file declared them."""
        return tuple(self.buildfile.rules)

    def closure(self, names: tuple[str, ...]) -> set[str]:
        """Every target needed to produce `names`, including `names`."""
        seen: set[str] = set()
        queue = [t for name in names for t in self.buildfile.expand(name)]
        while queue:
            target = queue.pop()
            if target in seen:
                continue
            seen.add(target)
            queue.extend(self.edges.get(target, ()))
        return seen

    def order(self, names: tuple[str, ...]) -> list[str]:
        """A topological order of the closure, stable against the build file.

        Ties are broken by declaration order, so two runs over the same build
        file produce the same plan.  A plan that shuffles between runs is a
        plan nobody can diff.
        """
        wanted = self.closure(names)
        remaining = [t for t in self.targets if t in wanted]
        done: set[str] = set()
        ordered: list[str] = []

        while remaining:
            progressed = False
            for target in list(remaining):
                if all(dep in done for dep in self.edges[target]):
                    ordered.append(target)
                    done.add(target)
                    remaining.remove(target)
                    progressed = True
            if not progressed:
                raise InternalError(
                    "the build graph has a loop but the cycle check passed",
                    hint="this is a bug in tenon; please report it",
                )
        return ordered

    def dependents(self) -> dict[str, tuple[str, ...]]:
        """The reverse edges: who would have to be rebuilt if X changed."""
        out: dict[str, list[str]] = {t: [] for t in self.targets}
        for target, deps in self.edges.items():
            for dep in deps:
                out[dep].append(target)
        return {k: tuple(v) for k, v in out.items()}

    def roots(self) -> tuple[str, ...]:
        return self.buildfile.roots()


def build(buildfile: Buildfile, root: str) -> Graph:
    """Check the build file against the disk and return the graph it means."""
    edges: dict[str, tuple[str, ...]] = {}
    sources: dict[str, tuple[str, ...]] = {}

    for target, rule in buildfile.rules.items():
        needs: list[str] = []
        source: list[str] = []
        for need in rule.needs:
            if need in buildfile.rules:
                needs.append(need)
            elif os.path.isdir(os.path.join(root, need)):
                raise GraphError(
                    f"{target!r} needs {need!r}, which is a directory",
                    hint="name the files inside it; tenon hashes files, not folders",
                    notes=[f"declared at line {rule.line}"],
                )
            elif _exists(root, need):
                source.append(need)
            else:
                raise GraphError(
                    f"{target!r} needs {need!r}, which nothing builds",
                    hint="add a 'target' block for it, or fix the path",
                    notes=[f"declared at line {rule.line}; paths are relative to the project root"],
                )
        edges[target] = tuple(needs)
        sources[target] = tuple(source)

    graph = Graph(buildfile=buildfile, root=root, edges=edges, sources=sources)
    cycle = _cycle(graph)
    if cycle:
        raise GraphError(
            "these targets need each other: " + " -> ".join(cycle),
            hint="a build graph has to be acyclic; break the loop",
            notes=["each arrow is a 'needs' entry"],
        )
    return graph


def _exists(root: str, path: str) -> bool:
    return os.path.exists(os.path.join(root, path))


def _cycle(graph: Graph) -> list[str] | None:
    """The first cycle found, as the path that closes it, or None."""
    white, grey, black = 0, 1, 2
    colour = {target: white for target in graph.targets}

    for start in graph.targets:
        if colour[start] != white:
            continue
        colour[start] = grey
        path = [start]
        work = [(start, iter(graph.edges[start]))]
        while work:
            node, edges = work[-1]
            descended = False
            for nxt in edges:
                if colour[nxt] == grey:
                    return path[path.index(nxt):] + [nxt]
                if colour[nxt] == white:
                    colour[nxt] = grey
                    path.append(nxt)
                    work.append((nxt, iter(graph.edges[nxt])))
                    descended = True
                    break
            if not descended:
                work.pop()
                path.pop()
                colour[node] = black
    return None
