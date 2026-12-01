"""OUT MAIN -- read MAIN, follow its 'include:' lines, and say what you read.

The depfile is the point.  The build file only declares data/main.txt, but the
command ends up reading whichever files main.txt happens to name, and it cannot
know them before it runs.  Writing them down afterwards is how a rule tells the
engine something it could not have been told up front.
"""

import os
import sys

out, main = sys.argv[1], sys.argv[2]
text = open(main, encoding="utf-8").read()

read = [main]
body = [text]
for line in text.splitlines():
    if line.startswith("include:"):
        other = line.split(":", 1)[1].strip()
        read.append(other)
        body.append(open(other, encoding="utf-8").read())

os.makedirs(os.path.dirname(out), exist_ok=True)
open(out, "w", encoding="utf-8", newline="\n").write("\n".join(body))
open(out.rsplit(".", 1)[0] + ".d", "w", encoding="utf-8", newline="\n").write(
    out + ": " + " ".join(read) + "\n"
)
