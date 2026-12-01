"""Reading ``build.tenon``.

The format is line oriented and indentation sensitive on purpose: a rule is a
head line plus the fields that belong to it, and belonging is visible rather
than implied by punctuation.

    target build/index.html
      run   {python} tools/page.py {in} {out}
      needs content/index.md templates/page.html
      env   SITE=tenon

A rule names exactly one output.  Multi-output commands exist in the world, but
supporting them means deciding which output owns the rule when two of them
disagree, and that is a question with no good answer.  One command, one file.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from .errors import BuildfileError, at

FIELDS = ("run", "needs", "env", "depfile")
PHONY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ABSOLUTE = re.compile(r"^(/|[A-Za-z]:(/|$))")


def normalise(raw: str) -> str:
    """Turn a written path into the one spelling the engine will use.

    Always forward slashes, never a leading ``./``, never a ``..`` that climbs
    out of the project.  A build engine that lets a rule write outside its own
    directory is a build engine that will eventually delete something it did
    not make.
    """
    text = raw.strip().replace("\\", "/")
    if not text:
        raise ValueError("an empty path")
    if _ABSOLUTE.match(text):
        raise ValueError("an absolute path is not allowed")
    parts: list[str] = []
    for piece in text.split("/"):
        if piece in ("", "."):
            continue
        if piece == "..":
            if not parts:
                raise ValueError("this path climbs out of the project")
            parts.pop()
            continue
        parts.append(piece)
    if not parts:
        raise ValueError("this path names the project root")
    return "/".join(parts)


@dataclass(frozen=True)
class Rule:
    """One command and the file it produces."""

    target: str
    command: str
    needs: tuple[str, ...] = ()
    env: tuple[tuple[str, str], ...] = ()
    depfile: str | None = None
    line: int = 0

    @property
    def env_map(self) -> dict[str, str]:
        return dict(self.env)

    def __str__(self) -> str:
        return self.target


@dataclass
class Buildfile:
    """Everything ``build.tenon`` said, in the order it said it."""

    rules: dict[str, Rule] = field(default_factory=dict)
    phony: dict[str, tuple[str, ...]] = field(default_factory=dict)
    default: tuple[str, ...] = ()
    source: str = "build.tenon"

    def __len__(self) -> int:
        return len(self.rules)

    def rule(self, target: str) -> Rule | None:
        return self.rules.get(target)

    def has(self, name: str) -> bool:
        return name in self.rules or name in self.phony

    def expand(self, name: str) -> tuple[str, ...]:
        """A name on the command line, turned into targets."""
        if name in self.phony:
            return self.phony[name]
        return (name,)

    def roots(self) -> tuple[str, ...]:
        """Targets that nothing else needs -- what a bare ``build`` means."""
        wanted: set[str] = set()
        for rule in self.rules.values():
            for need in rule.needs:
                if need in self.rules:
                    wanted.add(need)
        return tuple(t for t in self.rules if t not in wanted)


class _Block:
    """A rule while it is still being read."""

    __slots__ = ("target", "line", "command", "needs", "env", "depfile")

    def __init__(self, target: str, line: int) -> None:
        self.target = target
        self.line = line
        self.command = ""
        self.needs: list[str] = []
        self.env: list[tuple[str, str]] = []
        self.depfile: str | None = None

    def finish(self) -> Rule:
        return Rule(
            target=self.target,
            command=self.command,
            needs=tuple(self.needs),
            env=tuple(self.env),
            depfile=self.depfile,
            line=self.line,
        )


def parse(text: str, source: str = "build.tenon") -> Buildfile:
    """Parse a build file, or say exactly which line could not be read."""
    out = Buildfile(source=source)
    block: _Block | None = None
    phony: dict[str, tuple[tuple[str, ...], int]] = {}
    default: tuple[str, ...] = ()
    default_line = 0

    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        line = raw.strip()

        if raw[:1] not in (" ", "\t"):
            if block is not None:
                _commit(out, block, source)
                block = None
            word = line.split(None, 1)[0]
            # 'phony:' with no space is the same keyword with an empty body;
            # report it as a missing name rather than as an unknown word.
            if word.endswith(":") and word[:-1] in ("phony", "target", "default"):
                word = word[:-1]
            if word == "target":
                block = _target(line, number, out, source)
            elif word == "phony":
                name, members = _phony(line, number, out, phony, source)
                phony[name] = (members, number)
            elif word == "default":
                if default:
                    raise at(source, number, "default is already set")
                default = _names(line.partition(" ")[2], number, source)
                if not default:
                    raise at(source, number, "default needs at least one name")
                default_line = number
            elif word in FIELDS:
                raise at(
                    source,
                    number,
                    f"{word!r} has to be indented under a target",
                    hint="fields belong to the target above them, two spaces in",
                )
            else:
                close = difflib.get_close_matches(word, ("target", "phony", "default"), 1, 0.6)
                hint = f"did you mean {close[0]!r}?" if close else "write 'target PATH' to start a rule"
                raise BuildfileError(f"{source}:{number}: {word!r} is not something a build file says", hint=hint)
            continue

        if block is None:
            raise at(
                source,
                number,
                f"{line.split()[0]!r} does not belong to a target",
                hint="start a block with 'target PATH', then indent its fields",
            )
        _field(block, line, number, source)

    if block is not None:
        _commit(out, block, source)

    _resolve_phony(out, phony, source)
    _resolve_default(out, default, default_line, source)
    return out


def _target(line: str, number: int, out: Buildfile, source: str) -> _Block:
    given = line.partition(" ")[2].strip()
    if not given:
        raise at(source, number, "this target has no path", hint="write 'target build/report.html'")
    try:
        path = normalise(given)
    except ValueError as problem:
        raise at(source, number, f"{given!r}: {problem}") from None
    if path in out.rules:
        raise at(
            source,
            number,
            f"{path!r} is already built at line {out.rules[path].line}",
            hint="two rules for one file would race; keep one",
        )
    return _Block(path, number)


def _phony(line: str, number: int, out: Buildfile, phony: dict, source: str) -> tuple[str, tuple[str, ...]]:
    body = line.partition(" ")[2].strip()
    if not body:
        raise at(source, number, "phony needs a name")
    if ":" not in body:
        raise at(source, number, "a phony line needs a colon", hint="write 'phony all: dist/site.txt'")
    name, _, listed = body.partition(":")
    name = name.strip()
    if not name:
        raise at(source, number, "phony needs a name before the colon")
    if not PHONY_NAME.match(name):
        raise at(
            source,
            number,
            f"{name!r} is not a usable phony name",
            hint="phony names are plain words: letters, digits, '_', '-', '.'",
        )
    if name in phony:
        raise at(source, number, f"phony {name!r} is declared twice")
    members = _names(listed, number, source)
    if not members:
        raise at(source, number, f"phony {name!r} names nothing")
    return name, members


def _names(text: str, number: int, source: str) -> tuple[str, ...]:
    out: list[str] = []
    for piece in text.split():
        try:
            out.append(normalise(piece))
        except ValueError as problem:
            raise at(source, number, f"{piece!r}: {problem}") from None
    return tuple(out)


def _field(block: _Block, line: str, number: int, source: str) -> None:
    word, _, rest = line.partition(" ")
    rest = rest.strip()

    if word not in FIELDS:
        close = difflib.get_close_matches(word, FIELDS, 1, 0.6)
        hint = f"did you mean {close[0]!r}?" if close else f"a target takes {', '.join(FIELDS)}"
        raise BuildfileError(f"{source}:{number}: {word!r} is not a target field", hint=hint)

    if word == "run":
        if not rest:
            raise at(source, number, "run needs a command")
        if block.command:
            raise at(source, number, f"{block.target!r} already has a run line")
        block.command = rest
        return

    if word == "needs":
        if not rest:
            raise at(source, number, "needs needs at least one path")
        block.needs.extend(_names(rest, number, source))
        return

    if word == "env":
        if not rest:
            raise at(source, number, "env needs at least one KEY=VALUE")
        for piece in rest.split():
            key, sep, value = piece.partition("=")
            if not sep:
                raise at(source, number, f"{piece!r} is not KEY=VALUE", hint="write 'env SITE=tenon'")
            if not ENV_KEY.match(key):
                raise at(source, number, f"{key!r} is not an environment variable name")
            block.env.append((key, value))
        return

    if not rest:
        raise at(source, number, "depfile needs a path")
    if block.depfile is not None:
        raise at(source, number, f"{block.target!r} already has a depfile")
    try:
        path = normalise(rest)
    except ValueError as problem:
        raise at(source, number, f"{rest!r}: {problem}") from None
    if path == block.target:
        raise at(source, number, "a target cannot be its own depfile")
    block.depfile = path


def _commit(out: Buildfile, block: _Block, source: str) -> None:
    if not block.command.strip():
        raise at(
            source,
            block.line,
            f"{block.target!r} has nothing to run",
            hint="add an indented 'run COMMAND' line",
        )
    out.rules[block.target] = block.finish()


def _resolve_phony(out: Buildfile, phony: dict, source: str) -> None:
    for name, (members, line) in phony.items():
        if name in out.rules:
            raise at(
                source,
                line,
                f"phony {name!r} collides with a target of the same name",
                hint="a phony name stands in for targets; it cannot also be one",
            )
        for member in members:
            if member not in out.rules:
                raise at(
                    source,
                    line,
                    f"phony {name!r} names {member!r}, which no rule builds",
                    hint="a phony name can only stand for targets",
                )
        out.phony[name] = members


def _resolve_default(out: Buildfile, default: tuple[str, ...], line: int, source: str) -> None:
    for name in default:
        if not out.has(name):
            raise at(
                source,
                line,
                f"default names {name!r}, which is neither a target nor a phony name",
            )
    out.default = default
