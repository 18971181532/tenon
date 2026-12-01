"""OUT IN... -- join the inputs in the order they were declared."""

import sys

out = sys.argv[1]
pieces = [open(path, encoding="utf-8").read() for path in sys.argv[2:]]
open(out, "w", encoding="utf-8", newline="\n").write("\n".join(pieces))
