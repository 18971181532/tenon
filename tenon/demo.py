"""A project built from nothing, and five things done to it.

The demo exists to make one sentence visible: a rebuild that produces the same
bytes does not propagate.  Step 5 is the one that matters -- somebody scribbles
on an output, the output is rebuilt, and the page that depends on it is *not*
rebuilt, because after the rebuild the bytes were exactly what they had been.
A timestamp-based tool cannot tell the difference and rebuilds the whole tail.
"""

from __future__ import annotations

import os
import shutil
import tempfile

from .buildfile import parse
from .engine import Engine, Reporter
from .graph import build as build_graph
from .journal import Journal

BUILD = """\
# A small site.  One rule per output, one command per rule.
target build/a.html
  run   {python} tools/md2html.py {out} {in}
  needs content/a.md

target build/b.html
  run   {python} tools/md2html.py {out} {in}
  needs content/b.md

target build/c.html
  run   {python} tools/md2html.py {out} {in}
  needs content/c.md

target build/index.html
  run   {python} tools/page.py {out} {in}
  needs templates/page.html build/a.html build/b.html build/c.html

target build/style.css
  run   {python} tools/concat.py {out} {in}
  needs styles/base.css styles/extra.css

phony all: build/index.html build/style.css
default all
"""

MD2HTML = '''\
"""OUT IN -- the smallest markdown that is worth having."""

import sys

out, src = sys.argv[1], sys.argv[2]
lines = open(src, encoding="utf-8").read().splitlines()
pieces = []
for line in lines:
    if line.startswith("# "):
        pieces.append(f"<h1>{line[2:]}</h1>")
    elif line.startswith("- "):
        pieces.append(f"<li>{line[2:]}</li>")
    elif line.strip():
        pieces.append(f"<p>{line}</p>")
open(out, "w", encoding="utf-8", newline="\\n").write("\\n".join(pieces) + "\\n")
'''

PAGE = '''\
"""OUT TEMPLATE FRAGMENT... -- wrap the pages in the shell."""

import sys

out, template, fragments = sys.argv[1], sys.argv[2], sys.argv[3:]
body = []
for index, path in enumerate(fragments, start=1):
    text = open(path, encoding="utf-8").read()
    name = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    body.append(f'<section id="p{index}">{text}</section>')
shell = open(template, encoding="utf-8").read()
open(out, "w", encoding="utf-8", newline="\\n").write(shell.replace("{{body}}", "\\n".join(body)))
'''

CONCAT = '''\
"""OUT IN... -- join the inputs in the order they were declared."""

import sys

out = sys.argv[1]
pieces = [open(path, encoding="utf-8").read() for path in sys.argv[2:]]
open(out, "w", encoding="utf-8", newline="\\n").write("\\n".join(pieces))
'''

TEMPLATE = """\
<!doctype html>
<html lang="en">
<title>tenon demo</title>
<body>
{{body}}
</body>
</html>
"""

FILES = {
    "tools/md2html.py": MD2HTML,
    "tools/page.py": PAGE,
    "tools/concat.py": CONCAT,
    "templates/page.html": TEMPLATE,
    "content/a.md": "# A\n\nThe first page.\n",
    "content/b.md": "# B\n\n- one\n- two\n",
    "content/c.md": "# C\n\nThe third page.\n",
    "styles/base.css": "body { font: 16px/1.5 system-ui; }\n",
    "styles/extra.css": "h1 { letter-spacing: -0.02em; }\n",
    "build.tenon": BUILD,
}


def make(directory: str) -> str:
    """Write the demo project into `directory` and return the directory."""
    for name, text in FILES.items():
        path = os.path.join(directory, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    return directory


def run_demo(keep: str | None = None, ink=None) -> int:
    if ink is None:
        from .ink import Ink

        ink = Ink(False)

    clean_up = keep is None
    directory = os.path.abspath(keep) if keep else tempfile.mkdtemp(prefix="tenon-demo-")
    os.makedirs(directory, exist_ok=True)

    try:
        make(directory)
        print(f"  a small site in {directory}")
        print(ink.dim("  three pages, an index, a stylesheet -- five targets, three tools"))
        print()

        with open(os.path.join(directory, "build.tenon"), encoding="utf-8") as handle:
            buildfile = parse(handle.read())
        graph = build_graph(buildfile, directory)
        journal = Journal.load(os.path.join(directory, ".tenon"))
        engine = Engine(graph, journal, reporter=Reporter(quiet=True, ink=ink))

        def run(label: str, note: str = ""):
            result = engine.build(("all",), jobs=1)
            tally = f"{len(result.ran)} built, {len(result.skipped)} up to date"
            print(f"  {label}")
            if note:
                print(ink.dim(f"      {note}"))
            print(f"      {tally}" + (f"  {ink.red('failed')}" if not result.ok else ""))
            print()
            return result

        run("1. build everything")

        run("2. build again, nothing touched", "every fingerprint still matches")

        _touch(os.path.join(directory, "content/b.md"))
        run(
            "3. touch content/b.md: a new timestamp, the same bytes",
            "a timestamp is not a reason to do anything",
        )

        _write(os.path.join(directory, "content/b.md"), "# B\n\n- one\n- two\n- three\n")
        run(
            "4. edit content/b.md: one more bullet",
            "b.html changes, so the index that includes it changes too",
        )

        _write(
            os.path.join(directory, "build/a.html"),
            "<h1>A</h1>\n<p>somebody edited this by hand</p>\n",
        )
        result = run(
            "5. overwrite build/a.html with nonsense",
            "a.html is rebuilt; the index is NOT, because the bytes came back the same",
        )
        if result.ran != ["build/a.html"]:
            print(ink.red("      expected exactly build/a.html to run"))
            return 1

        statuses = engine.forecast(("all",))
        print("  plan, at the end")
        for status in statuses:
            mark = "up to date" if status.clean else "will build"
            print(f"      {status.target:<20} {mark}")
        print()
        print(ink.dim("  the journal is a text file; look at it:"))
        print(f"      {os.path.join(directory, '.tenon', 'journal')}")
        return 0
    finally:
        if clean_up:
            shutil.rmtree(directory, ignore_errors=True)


def _touch(path: str) -> None:
    """Move the timestamp without changing a single byte."""
    stamp = os.stat(path).st_mtime + 3600
    os.utime(path, (stamp, stamp))


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
