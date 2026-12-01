"""A temporary project, and the shortest way to ask it questions."""

from __future__ import annotations

import os
import shutil
import tempfile

from tenon.buildfile import parse
from tenon.engine import Engine, Reporter
from tenon.graph import build as build_graph
from tenon.journal import Journal

#: A command that writes its second argument to the file named by its first.
#: Small, portable, and the same on every platform tenon runs on.
EMIT = (
    "import sys\n"
    "path, text = sys.argv[1], sys.argv[2]\n"
    "open(path, 'w', encoding='utf-8', newline='\\n').write(text + '\\n')\n"
)


#: A command that copies its input to its output, uppercased, so that a chain
#: of targets really does depend on the bytes of the one before it.
COPY = (
    "import sys\n"
    "text = open(sys.argv[2], encoding='utf-8').read()\n"
    "open(sys.argv[1], 'w', encoding='utf-8', newline='\\n').write(text.upper())\n"
)


class Project:
    """A directory with a build file in it, and nothing else to worry about."""

    def __init__(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tenon-test-")

    # -- files -----------------------------------------------------------

    def write(self, name: str, text: str) -> "Project":
        path = os.path.join(self.root, name)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return self

    def read(self, name: str) -> str:
        with open(os.path.join(self.root, name), encoding="utf-8") as handle:
            return handle.read()

    def path(self, name: str) -> str:
        return os.path.join(self.root, name)

    def exists(self, name: str) -> bool:
        return os.path.exists(os.path.join(self.root, name))

    def remove(self, name: str) -> None:
        os.remove(os.path.join(self.root, name))

    def touch(self, name: str) -> None:
        """Move the timestamp without moving a byte."""
        full = os.path.join(self.root, name)
        stamp = os.stat(full).st_mtime + 7200
        os.utime(full, (stamp, stamp))

    # -- the engine ------------------------------------------------------

    def buildfile(self):
        with open(os.path.join(self.root, "build.tenon"), encoding="utf-8") as handle:
            return parse(handle.read())

    def graph(self):
        return build_graph(self.buildfile(), self.root)

    def journal(self) -> Journal:
        return Journal.load(os.path.join(self.root, ".tenon"))

    def engine(self, quiet: bool = True) -> Engine:
        graph = self.graph()
        journal = self.journal()
        return Engine(graph, journal, reporter=Reporter(silent=quiet))

    def build(self, *names: str, jobs: int = 1):
        engine = self.engine()
        chosen = tuple(names) if names else tuple(engine.buildfile.rules)
        return engine.build(chosen, jobs=jobs)

    def status(self, target: str):
        return self.engine().status(target)

    def forecast(self, *names: str):
        engine = self.engine()
        chosen = tuple(names) if names else tuple(engine.buildfile.rules)
        return engine.forecast(chosen)

    def clean_up(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


def simple(text: str = "x") -> str:
    """A one-target project whose command writes `text`."""
    return (
        "target out/a.txt\n"
        f"  run {{python}} tools/emit.py {{out}} {text}\n"
        "  needs src/s.txt\n"
    )
