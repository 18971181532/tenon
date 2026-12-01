"""Deciding what to run, and running it.

The whole engine turns on one comparison.  For a target T, the journal says:

    when I last finished T, the command was C, the environment was E, the
    files I read hashed to I, and the file I wrote hashed to O.

A later run asks whether that sentence is still true.  If C, E and I still
hash the way they did, and O is still what is on disk, then nothing T could
have observed has changed, so T does not need to run.  Any other answer -- a
file that changed, a file that vanished, an output somebody edited, a command
somebody edited, a target that was never built -- means the sentence is false
and T runs.

Note what is not in that list: the clock.  A file whose timestamp moved but
whose bytes did not is not a reason to do anything.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

from . import digest
from .buildfile import Buildfile, Rule, normalise
from .errors import BuildfileError, InternalError
from .graph import Graph
from .journal import Entry, Journal

PLACEHOLDER = ("in", "out", "python")


@dataclass(frozen=True)
class Reason:
    """Why a target is not up to date, in a form a person can read."""

    code: str
    detail: tuple[str, ...] = ()

    def __str__(self) -> str:
        if self.code == "never":
            return "never built"
        if self.code == "command":
            return "the command changed"
        if self.code == "env":
            return "the environment changed"
        if self.code == "inputs":
            if len(self.detail) == 1:
                return f"{self.detail[0]} changed"
            return f"{len(self.detail)} inputs changed"
        if self.code == "outputs":
            return f"{self.detail[0]} is not what the build left behind"
        if self.code == "contingent":
            return f"depends on {self.detail[0]}, which is being rebuilt"
        if self.code == "fingerprint":
            return "the fingerprint recipe changed"
        return self.code


@dataclass(frozen=True)
class Status:
    target: str
    reason: Reason | None

    @property
    def clean(self) -> bool:
        return self.reason is None


@dataclass
class Failure:
    target: str
    blocked: bool
    command: str = ""
    status: int = 0
    output: str = ""

    @property
    def kind(self) -> str:
        return "blocked" if self.blocked else "failed"


@dataclass
class Result:
    ran: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failures: list[Failure] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.failures


def expand(rule: Rule, python: str | None = None) -> str:
    """Substitute the placeholders in a command.

    ``{in}`` is the declared inputs and nothing else.  Dynamic dependencies are
    deliberately left out: they are discovered by running the command, so a
    command that mentioned them would mean a different command on the second
    build than on the first, and every target would rebuild forever.
    """
    interpreter = python or sys.executable
    inputs = " ".join(_quote(path) for path in rule.needs)
    command = rule.command
    for name, value in (("in", inputs), ("out", _quote(rule.target)), ("python", _quote(interpreter))):
        command = command.replace("{" + name + "}", value)
    return command


def _quote(text: str) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline([text])
    return shlex.quote(text)


def fingerprint(command: str, env: dict[str, str], inputs: dict[str, str]) -> str:
    """The one number that decides everything.

    It is a hash of exactly what the command could observe: the bytes it will
    run, the variables it was given, and the bytes of every file it reads.
    """
    builder = digest.Builder("tenon/fingerprint/1")
    builder.field("command", command)
    builder.mapping("env", env)
    builder.mapping("inputs", inputs)
    return builder.digest()


class Engine:
    """One build, over one graph, against one journal."""

    def __init__(
        self,
        graph: Graph,
        journal: Journal,
        python: str | None = None,
        reporter: "Reporter | None" = None,
    ) -> None:
        self.graph = graph
        self.buildfile: Buildfile = graph.buildfile
        self.journal = journal
        self.root = graph.root
        self.python = python or sys.executable
        self.reporter = reporter or Reporter()
        self._lock = threading.Lock()

    # -- asking ----------------------------------------------------------

    def status(self, target: str) -> Status:
        """Is this target up to date, and if not, why not?"""
        rule = self.buildfile.rules[target]
        entry = self.journal.get(target)
        if entry is None:
            return Status(target, Reason("never"))

        command = expand(rule, self.python)
        env = rule.env_map
        inputs = self._inputs(rule, entry.discovered)

        if command != entry.command:
            return Status(target, Reason("command"))
        if env != entry.env:
            return Status(target, Reason("env"))

        changed = _differences(entry.inputs, inputs)
        if changed:
            return Status(target, Reason("inputs", tuple(changed)))

        for path, recorded in sorted(entry.outputs.items()):
            if digest.of_file(self._at(path)) != recorded:
                return Status(target, Reason("outputs", (path,)))

        if fingerprint(command, env, inputs) != entry.fingerprint:
            return Status(target, Reason("fingerprint"))
        return Status(target, None)

    def forecast(self, names: tuple[str, ...]) -> list[Status]:
        """What a build would do, before doing any of it.

        Three answers, not two.  A target is *going* to build when it has a
        reason of its own -- never built, an edited output, a changed source.
        A target is *maybe* going to build when the only thing wrong with it is
        an input that is itself being rebuilt: if that rebuild produces the
        bytes the journal recorded, this target never runs.  Anything else is
        up to date.

        The distinction is real, not decoration.  In the demo, scribbling on
        ``build/a.html`` makes it build and leaves the index alone, because the
        rebuilt page came out byte for byte the way it was.
        """
        order = self.graph.order(names)
        own = {target: self.status(target) for target in order}
        unsettled: set[str] = set()
        out: list[Status] = []

        for target in order:
            state = own[target]
            upstream = [d for d in self.graph.edges[target] if d in unsettled]
            if not state.clean and _blames(state.reason, upstream):
                out.append(Status(target, Reason("contingent", (upstream[0],))))
                unsettled.add(target)
            elif state.clean and upstream:
                out.append(Status(target, Reason("contingent", (upstream[0],))))
                unsettled.add(target)
            else:
                out.append(state)
                if not state.clean:
                    unsettled.add(target)
        return out

    def _at(self, path: str) -> str:
        return os.path.join(self.root, path)

    def _inputs(self, rule: Rule, discovered: tuple[str, ...] = ()) -> dict[str, str]:
        paths = list(rule.needs)
        for path in discovered:
            if path not in paths:
                paths.append(path)
        return {path: digest.of_file(self._at(path)) for path in paths}

    # -- doing -----------------------------------------------------------

    def build(self, names: tuple[str, ...], jobs: int = 1) -> Result:
        order = self.graph.order(names)
        result = Result()
        started = time.monotonic()
        failed: dict[str, Failure] = {}
        skipped: set[str] = set()
        finished: set[str] = set()

        pending = list(order)
        position = {target: index for index, target in enumerate(order)}

        with _Pool(jobs) as pool:
            inflight: dict[object, str] = {}
            while pending or inflight:
                launched = False
                for target in sorted(pending, key=lambda t: position[t]):
                    blocked_by = [d for d in self.graph.edges[target] if d in failed]
                    if blocked_by:
                        failed[target] = Failure(target, blocked=True)
                        result.failures.append(failed[target])
                        pending.remove(target)
                        continue
                    if any(d not in finished for d in self.graph.edges[target]):
                        continue
                    pending.remove(target)
                    state = self.status(target)
                    if state.clean:
                        skipped.add(target)
                        finished.add(target)
                        self.reporter.skipped(target)
                        continue
                    inflight[pool.submit(self._run, target, state.reason)] = target
                    launched = True

                if inflight:
                    for future, target in pool.harvest(inflight):
                        del inflight[future]
                        outcome = future.result()
                        finished.add(target)
                        if isinstance(outcome, Failure):
                            failed[target] = outcome
                            result.failures.append(outcome)
                            self.reporter.failed(outcome)
                        else:
                            result.ran.append(target)
                elif not launched and pending:
                    pending.clear()
                    raise InternalError(
                        "the build stalled with work left over",
                        hint="this is a bug in tenon; please report it",
                    )

        result.skipped = [t for t in order if t in skipped]
        result.seconds = time.monotonic() - started
        self.journal.save()
        return result

    def _run(self, target: str, reason: Reason | None) -> "Failure | str":
        rule = self.buildfile.rules[target]
        command = expand(rule, self.python)
        self.reporter.started(target, reason)

        for path in [rule.target, rule.depfile]:
            if path:
                parent = os.path.dirname(self._at(path))
                if parent:
                    os.makedirs(parent, exist_ok=True)

        environment = dict(os.environ)
        environment.update(rule.env_map)

        began = time.monotonic()
        try:
            done = subprocess.run(
                command,
                shell=True,
                cwd=self.root,
                env=environment,
                capture_output=True,
                text=True,
                errors="replace",
            )
        except OSError as problem:
            return Failure(target, blocked=False, command=command, status=127, output=str(problem))

        if done.returncode != 0:
            return Failure(
                target,
                blocked=False,
                command=command,
                status=done.returncode,
                output=(done.stdout or "") + (done.stderr or ""),
            )

        discovered = tuple(path for path in self._read_depfile(rule) if path not in rule.needs)
        inputs = self._inputs(rule, discovered)
        outputs = {rule.target: digest.of_file(self._at(rule.target))}
        entry = Entry(
            target=rule.target,
            fingerprint=fingerprint(command, rule.env_map, inputs),
            inputs=inputs,
            outputs=outputs,
            discovered=discovered,
            command=command,
            env=rule.env_map,
        )
        with self._lock:
            self.journal.record(entry)
        self.reporter.finished(target, time.monotonic() - began)
        return target

    def _read_depfile(self, rule: Rule) -> tuple[str, ...]:
        if not rule.depfile:
            return ()
        path = self._at(rule.depfile)
        if not os.path.exists(path):
            # A rule that promised a depfile and did not write one is not an
            # error: it may have had nothing to add.  It is worth knowing
            # about, though, so -v says so.
            self.reporter.note(f"{rule.depfile} was not written")
            return ()
        found: list[str] = []
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for number, line in enumerate(handle, start=1):
                text = line.split("#", 1)[0].strip()
                if not text:
                    continue
                if ":" in text:
                    text = text.split(":", 1)[1]
                for piece in text.split():
                    try:
                        candidate = normalise(piece)
                    except ValueError as problem:
                        raise BuildfileError(
                            f"{rule.depfile}:{number}: {piece!r}: {problem}",
                            hint="a depfile lists files inside the project",
                        ) from None
                    if candidate not in found:
                        found.append(candidate)
        return tuple(found)


def _differences(old: dict[str, str], new: dict[str, str]) -> list[str]:
    """Which files changed, appeared, or went away, in a stable order."""
    out: list[str] = []
    for path in sorted(set(old) | set(new)):
        if old.get(path) != new.get(path):
            out.append(path)
    return out


def _blames(reason: Reason | None, upstream: list[str]) -> bool:
    """Is this target dirty *because* of one of these targets?"""
    if reason is None or reason.code != "inputs":
        return False
    return any(path in upstream for path in reason.detail)


class _Pool:
    """A thread pool that stays out of the way when there is one job.

    Subprocesses release the GIL, so threads really do run commands in
    parallel; nothing here is CPU bound.
    """

    def __init__(self, jobs: int) -> None:
        self.jobs = max(1, jobs)
        self._pool = None

    def __enter__(self) -> "_Pool":
        if self.jobs > 1:
            from concurrent.futures import ThreadPoolExecutor

            self._pool = ThreadPoolExecutor(max_workers=self.jobs)
        return self

    def __exit__(self, *exc) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=True)

    def submit(self, function, *args):
        if self._pool is None:
            return _Done(function(*args))
        return self._pool.submit(function, *args)

    def harvest(self, inflight):
        if self._pool is None:
            return list(inflight.items())
        from concurrent.futures import FIRST_COMPLETED, wait

        done, _ = wait(list(inflight), return_when=FIRST_COMPLETED)
        return [(future, inflight[future]) for future in done]


class _Done:
    """What a one-job submit returns: a future that already finished."""

    def __init__(self, value) -> None:
        self._value = value

    def result(self):
        return self._value


class Reporter:
    """Progress lines, in one place so they can be silenced or coloured."""

    def __init__(
        self,
        quiet: bool = False,
        verbose: bool = False,
        ink=None,
        stream=None,
        silent: bool = False,
    ) -> None:
        #: ``quiet`` drops the running commentary but keeps failures; ``silent``
        #: drops everything, which is what a test or an embedding caller wants.
        self.quiet = quiet
        self.verbose = verbose
        self.ink = ink
        self.stream = stream
        self.silent = silent
        self._lock = threading.Lock()

    def _say(self, text: str) -> None:
        if self.quiet or self.silent:
            return
        with self._lock:
            print(text, file=self.stream, flush=True)

    def started(self, target: str, reason: Reason | None) -> None:
        if self.verbose:
            why = f"  ({reason})" if reason else ""
            self._say(f"  run   {target}{why}")

    def finished(self, target: str, seconds: float) -> None:
        if not self.verbose:
            self._say(f"  made  {target}")
        else:
            self._say(f"        {target}  {seconds * 1000:.0f} ms")

    def skipped(self, target: str) -> None:
        if self.verbose:
            self._say(f"  ok    {target}")

    def failed(self, failure: Failure) -> None:
        # A failure is the one thing --quiet does not silence.  A build that
        # exits 1 having printed nothing is a build nobody can debug.
        if self.silent:
            return
        with self._lock:
            stream = self.stream
            print(f"  {failure.kind:<5} {failure.target}", file=stream, flush=True)
            if failure.blocked:
                print("        a target it needs did not build", file=stream, flush=True)
                return
            if failure.command:
                print(f"        {failure.command}", file=stream, flush=True)
            for line in (failure.output or "").rstrip().splitlines():
                print(f"        {line}", file=stream, flush=True)

    def note(self, text: str) -> None:
        if self.verbose and not self.silent:
            self._say(f"  note  {text}")
