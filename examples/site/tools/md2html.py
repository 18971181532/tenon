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
open(out, "w", encoding="utf-8", newline="\n").write("\n".join(pieces) + "\n")
