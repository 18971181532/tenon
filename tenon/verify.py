"""Checking the journal against the disk, without building anything.

A build cache is a box of claims.  ``verify`` opens the box and asks whether
each claim is still true: is the file the build left behind still there, and
is it still the same bytes?

This is not the same question the build itself asks.  The build asks "may I
skip this work?" and is happy to answer no.  `verify` asks "is the record
honest?" and is only happy when it is.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from . import digest
from .graph import Graph
from .journal import Journal


@dataclass(frozen=True)
class Finding:
    """One place where the journal and the disk disagree."""

    code: str
    target: str
    path: str
    detail: str

    @property
    def alarming(self) -> bool:
        """Whether this means the record is wrong, rather than merely empty."""
        return self.code in ("modified", "missing")

    def __str__(self) -> str:
        return f"{self.path}: {self.detail}"


def verify(graph: Graph, journal: Journal, names: tuple[str, ...]) -> list[Finding]:
    """Compare every recorded output against what is actually on disk."""
    findings: list[Finding] = []
    wanted = graph.order(names)

    for target in wanted:
        entry = journal.get(target)
        if entry is None:
            findings.append(
                Finding("unbuilt", target, target, "no record of this target ever being built")
            )
            continue
        for path, recorded in sorted(entry.outputs.items()):
            now = digest.of_file(os.path.join(graph.root, path))
            if now == digest.ABSENT:
                findings.append(Finding("missing", target, path, "the build wrote this; it is gone"))
            elif now != recorded:
                findings.append(
                    Finding(
                        "modified",
                        target,
                        path,
                        "changed after the build wrote it, so the record no longer describes it",
                    )
                )

    for target in sorted(journal.entries):
        if target not in graph.buildfile.rules:
            findings.append(
                Finding("orphan", target, target, "the journal knows this target; the build file does not")
            )

    return findings


def _targets(number: int) -> str:
    return f"{number} target" if number == 1 else f"{number} targets"


def render(findings: list[Finding], checked: int, ink) -> str:
    """A report that leads with the alarming things and ends with a count."""
    alarming = [f for f in findings if f.alarming]
    quiet = [f for f in findings if not f.alarming]

    lines: list[str] = []
    if not findings:
        return ink.green(f"  the journal agrees with the disk: {_targets(checked)} checked")

    for finding in alarming:
        lines.append(f"  {ink.red(finding.code.ljust(8))}  {finding.path}")
        lines.append(f"            {ink.dim(finding.detail)}")
    for finding in quiet:
        lines.append(f"  {ink.dim(finding.code.ljust(8))}  {finding.path}")
        lines.append(f"            {ink.dim(finding.detail)}")

    lines.append("")
    if alarming:
        lines.append(
            f"  {len(alarming)} record{'s' if len(alarming) != 1 else ''} "
            f"out of {checked} no longer describe{'s' if len(alarming) == 1 else ''} the disk"
        )
        lines.append(ink.dim("  a build would fix these; nothing here is a reason to panic"))
    else:
        lines.append(f"  {_targets(checked)} checked, nothing to correct")
    return "\n".join(lines)
