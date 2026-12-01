#!/usr/bin/env python3
"""A synthetic project, timed cold, warm, and after one edit.

    python examples/bench.py [N]

N pages are copied into N outputs, and one target gathers them all.  The three
numbers that matter are: how long a cold build takes, how long a build with
nothing to do takes, and how many targets run after a single source changes.
The third one should be two -- the page and the gather -- no matter what N is.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tenon.buildfile import parse  # noqa: E402
from tenon.engine import Engine, Reporter  # noqa: E402
from tenon.graph import build as build_graph  # noqa: E402
from tenon.journal import Journal  # noqa: E402

COPY = (
    "import sys\n"
    "text = open(sys.argv[2], encoding='utf-8').read()\n"
    "open(sys.argv[1], 'w', encoding='utf-8', newline='\\n').write(text.upper())\n"
)


def make(root: str, count: int) -> None:
    os.makedirs(os.path.join(root, "tools"), exist_ok=True)
    os.makedirs(os.path.join(root, "src"), exist_ok=True)
    with open(os.path.join(root, "tools", "copy.py"), "w", encoding="utf-8") as handle:
        handle.write(COPY)

    rules = []
    for index in range(count):
        with open(os.path.join(root, "src", f"f{index}.txt"), "w", encoding="utf-8") as handle:
            handle.write(f"page {index}\n")
        rules.append(
            f"target out/g{index}.txt\n"
            f"  run {{python}} tools/copy.py {{out}} {{in}}\n"
            f"  needs src/f{index}.txt\n"
        )
    gathered = " ".join(f"out/g{index}.txt" for index in range(count))
    rules.append(
        "target dist/all.txt\n"
        "  run {python} tools/copy.py {out} {in}\n"
        f"  needs {gathered}\n"
    )
    with open(os.path.join(root, "build.tenon"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(rules))


def time_build(root: str, jobs: int):
    with open(os.path.join(root, "build.tenon"), encoding="utf-8") as handle:
        buildfile = parse(handle.read())
    graph = build_graph(buildfile, root)
    journal = Journal.load(os.path.join(root, ".tenon"))
    engine = Engine(graph, journal, reporter=Reporter(silent=True))
    began = time.monotonic()
    result = engine.build(("dist/all.txt",), jobs=jobs)
    return result, time.monotonic() - began


def main() -> int:
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    root = tempfile.mkdtemp(prefix="tenon-bench-")
    try:
        make(root, count)
        print(f"  {count + 1} targets, {count} sources")
        print()
        print("  what was done                        ran   seconds")
        print("  -----------------------------------  ----  -------")

        cold, seconds = time_build(root, jobs=1)
        print(f"  cold build, one job                 {len(cold.ran):>4}  {seconds:>7.2f}")

        warm, seconds = time_build(root, jobs=1)
        print(f"  build again, nothing changed        {len(warm.ran):>4}  {seconds:>7.2f}")

        with open(os.path.join(root, "src", "f0.txt"), "w", encoding="utf-8") as handle:
            handle.write("page 0, edited\n")
        edited, seconds = time_build(root, jobs=1)
        print(f"  one source edited                   {len(edited.ran):>4}  {seconds:>7.2f}")

        with open(os.path.join(root, "src", "f1.txt"), "a", encoding="utf-8") as handle:
            handle.write("more\n")
        shutil.rmtree(os.path.join(root, "out"), ignore_errors=True)
        cold, seconds = time_build(root, jobs=8)
        print(f"  rebuilt from scratch, eight jobs    {len(cold.ran):>4}  {seconds:>7.2f}")
        return 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
