"""tenon -- a build engine that never asks what time it is.

The public surface is small on purpose: parse a build file, turn it into a
graph, ask whether a target is up to date, and if it is not, run it and write
down what happened.  Everything else in the package is one of those four
things done carefully.
"""

from __future__ import annotations

from .buildfile import Buildfile, Rule, normalise, parse
from .engine import Engine, Reason, Result, Status, expand, fingerprint
from .errors import (
    BuildfileError,
    GraphError,
    InternalError,
    JournalError,
    TenonError,
    UsageError,
)
from .graph import Graph
from .graph import build as build_graph
from .journal import Entry, Journal
from .verify import Finding, verify

__version__ = "1.0.0"

__all__ = [
    "Buildfile",
    "BuildfileError",
    "Engine",
    "Entry",
    "Finding",
    "Graph",
    "GraphError",
    "InternalError",
    "Journal",
    "JournalError",
    "Reason",
    "Result",
    "Rule",
    "Status",
    "TenonError",
    "UsageError",
    "__version__",
    "build_graph",
    "expand",
    "fingerprint",
    "normalise",
    "parse",
    "verify",
]
