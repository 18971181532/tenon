"""OUT TEMPLATE FRAGMENT... -- wrap the pages in the shell."""

import sys

out, template, fragments = sys.argv[1], sys.argv[2], sys.argv[3:]
body = []
for index, path in enumerate(fragments, start=1):
    text = open(path, encoding="utf-8").read()
    name = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    body.append(f'<section id="p{index}">{text}</section>')
shell = open(template, encoding="utf-8").read()
open(out, "w", encoding="utf-8", newline="\n").write(shell.replace("{{body}}", "\n".join(body)))
