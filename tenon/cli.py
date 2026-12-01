"""The command line.

Nine verbs, three exit codes.  0 means it worked, 1 means the build ran and
something failed, 2 means the question could not be asked at all (a build file
that does not parse, a target that does not exist, a bad flag).  Keeping "the
build failed" apart from "I could not start" is the difference between a script
that retries and a script that stops.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .buildfile import Buildfile, normalise, parse
from .engine import Engine, Reporter, expand
from .errors import TenonError, UsageError
from .graph import Graph, build as build_graph
from .ink import chooser
from .journal import Journal
from .plan import impact, render_impact, render_plan, verdicts
from .verify import render as render_verify
from .verify import verify as verify_journal

BUILD_FILE = "build.tenon"
STATE = ".tenon"
EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2


# ---------------------------------------------------------------- plumbing


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "-C",
        "--directory",
        default=argparse.SUPPRESS,
        metavar="DIR",
        help="run as if tenon had been started in DIR (default: .)",
    )
    common.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default=argparse.SUPPRESS,
        help="colour the report (default: only when stdout is a terminal)",
    )

    parser = argparse.ArgumentParser(
        prog="tenon",
        parents=[common],
        description=(
            "A build engine that never asks what time it is. A target is up to "
            "date only when its command, its environment and the bytes of every "
            "file it reads all hash to what the last build recorded."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    def add(name: str, help_text: str) -> argparse.ArgumentParser:
        return subparsers.add_parser(name, parents=[common], help=help_text, description=help_text)

    build = add("build", "build the named targets, or the default ones")
    build.add_argument("targets", nargs="*", metavar="TARGET")
    build.add_argument("-j", "--jobs", type=int, default=1, metavar="N", help="run N commands at once")
    build.add_argument("-v", "--verbose", action="store_true", help="say why each target ran or did not")
    build.add_argument("-q", "--quiet", action="store_true", help="say nothing but failures")
    build.add_argument("--json", action="store_true", help="report the run as JSON")

    plan = add("plan", "say what a build would do, without doing it")
    plan.add_argument("targets", nargs="*", metavar="TARGET")
    plan.add_argument("--json", action="store_true")

    why = add("why", "which targets care about a file, and how far the worry spreads")
    why.add_argument("path", metavar="PATH")
    why.add_argument("--json", action="store_true")

    graph = add("graph", "print the graph")
    graph.add_argument("targets", nargs="*", metavar="TARGET")
    graph.add_argument("--dot", action="store_true", help="emit Graphviz DOT instead of a tree")
    graph.add_argument("--json", action="store_true")

    check = add("verify", "check that each recorded output is still what the build wrote")
    check.add_argument("targets", nargs="*", metavar="TARGET")
    check.add_argument("--json", action="store_true")

    clean = add("clean", "delete the build outputs, and forget them")
    clean.add_argument("targets", nargs="*", metavar="TARGET")
    clean.add_argument("-n", "--dry-run", action="store_true", help="say what would go, and stop")
    clean.add_argument("--all", action="store_true", help="clean every target in the build file")

    subparsers.add_parser("compact", parents=[common], help="fold the journal log into its snapshot")

    demo = add("demo", "build a small project from nothing and show what changes when")
    demo.add_argument("--keep", metavar="DIR", help="write the demo project to DIR and leave it")

    subparsers.add_parser("version", parents=[common], help="print the version and stop")
    return parser


def _context(args) -> tuple[Buildfile, Graph, Journal, Engine]:
    root = os.path.abspath(getattr(args, "directory", "."))
    source = os.path.join(root, BUILD_FILE)
    if not os.path.exists(source):
        raise UsageError(
            f"there is no {BUILD_FILE} in {root}",
            hint="run tenon from the project root, or pass -C DIR",
        )
    try:
        with open(source, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as problem:
        raise UsageError(f"cannot read {source}: {problem}") from None

    buildfile = parse(text, BUILD_FILE)
    graph = build_graph(buildfile, root)
    journal = Journal.load(os.path.join(root, STATE))
    engine = Engine(graph, journal)
    return buildfile, graph, journal, engine


def _selection(buildfile: Buildfile, names: list[str]) -> tuple[str, ...]:
    if names:
        chosen: list[str] = []
        for name in names:
            if not buildfile.has(name):
                raise UsageError(
                    f"there is no target or phony name {name!r}",
                    hint="run 'tenon graph' to see what there is",
                )
            chosen.append(name)
        return tuple(chosen)
    if buildfile.default:
        return buildfile.default
    roots = buildfile.roots()
    if not roots:
        raise UsageError("this build file has no targets")
    return roots


# ------------------------------------------------------------------ verbs


def _build(args, ink) -> int:
    buildfile, graph, journal, engine = _context(args)
    names = _selection(buildfile, args.targets)
    # With --json the report is the machine's; progress goes to stderr so the
    # two do not end up on the same line.
    reporter = Reporter(
        quiet=args.quiet,
        verbose=args.verbose,
        ink=ink,
        stream=sys.stderr if args.json else None,
    )
    engine.reporter = reporter

    result = engine.build(names, jobs=args.jobs)
    count = len(result.ran) + len(result.skipped)

    if args.json:
        payload = {
            "ok": result.ok,
            "ran": result.ran,
            "skipped": result.skipped,
            "failures": [
                {
                    "target": failure.target,
                    "kind": failure.kind,
                    "status": failure.status,
                    "output": failure.output,
                }
                for failure in result.failures
            ],
            "seconds": round(result.seconds, 3),
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return EXIT_OK if result.ok else EXIT_FAILED

    if not args.quiet or not result.ok:
        if result.ok:
            if count == 0:
                print(ink.dim("  nothing to build"))
            else:
                built = len(result.ran)
                print(
                    f"  {built} built, {len(result.skipped)} up to date, "
                    f"{result.seconds:.2f}s"
                )
        else:
            stopped = [f for f in result.failures if not f.blocked]
            blocked = len(result.failures) - len(stopped)
            tally = f"  {len(result.ran)} built, {len(stopped)} failed"
            if blocked:
                tally += f", {blocked} blocked"
            print(f"{tally}, {result.seconds:.2f}s")
    return EXIT_OK if result.ok else EXIT_FAILED


def _plan(args, ink) -> int:
    buildfile, graph, journal, engine = _context(args)
    names = _selection(buildfile, args.targets)
    statuses = engine.forecast(names)

    if args.json:
        payload = {
            "targets": [
                {
                    "target": status.target,
                    "verdict": (
                        "clean"
                        if status.clean
                        else ("maybe" if str(status.reason).startswith("depends on") else "dirty")
                    ),
                    "reason": None if status.clean else str(status.reason),
                }
                for status in statuses
            ],
            "to_build": sum(1 for status in statuses if not status.clean),
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return EXIT_OK

    print(render_plan(statuses, ink))
    return EXIT_OK


def _why(args, ink) -> int:
    buildfile, graph, journal, engine = _context(args)
    try:
        path = normalise(args.path)
    except ValueError as problem:
        raise UsageError(f"{args.path!r}: {problem}") from None

    known = path in buildfile.rules or any(path in sources for sources in graph.sources.values())
    if not known:
        raise UsageError(
            f"nothing in this build reads {path!r}",
            hint="the path is relative to the project root",
        )

    found = impact(graph, path)
    states = verdicts(engine, [item.target for item in found])

    if args.json:
        payload = {
            "path": path,
            "impacts": [
                {
                    "target": item.target,
                    "depth": item.depth,
                    "clean": states[item.target].clean,
                    "reason": (
                        None if states[item.target].clean else str(states[item.target].reason)
                    ),
                }
                for item in found
            ],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return EXIT_OK

    print(render_impact(graph, path, found, engine, ink))
    return EXIT_OK


def _graph(args, ink) -> int:
    buildfile, graph, journal, engine = _context(args)
    names = _selection(buildfile, args.targets)
    order = graph.order(names)

    if args.json:
        payload = {
            "targets": [
                {
                    "target": target,
                    "needs": list(graph.edges[target]),
                    "sources": list(graph.sources[target]),
                }
                for target in order
            ]
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return EXIT_OK

    if args.dot:
        print("digraph tenon {")
        print("  rankdir=LR;")
        for target in order:
            shape = "box" if graph.sources[target] else "ellipse"
            print(f'  "{target}" [shape={shape}];')
            for need in graph.edges[target]:
                print(f'  "{need}" -> "{target}";')
        print("}")
        return EXIT_OK

    print(_ascii_graph(graph, order, ink))
    return EXIT_OK


def _ascii_graph(graph: Graph, order: list[str], ink) -> str:
    reachable = set(order)
    order_index = {t: i for i, t in enumerate(order)}
    needed = {dep for target in order for dep in graph.edges[target] if dep in reachable}
    roots = [t for t in order if t not in needed]
    lines: list[str] = []
    seen: set[str] = set()

    def walk(target: str, prefix: str, is_last: bool, is_root: bool) -> None:
        elbow = "" if is_root else ("└─ " if is_last else "├─ ")
        if target in seen:
            lines.append(f"{prefix}{elbow}{target}  {ink.dim('(shown above)')}")
            return
        seen.add(target)
        sources = graph.sources[target]
        tail = ink.dim(f"  ← {', '.join(sources)}") if sources else ""
        lines.append(f"{prefix}{elbow}{target}{tail}")
        children = sorted(
            (dep for dep in graph.edges[target] if dep in reachable),
            key=lambda t: order_index.get(t, 0),
        )
        step = "" if is_root else ("   " if is_last else "│  ")
        for index, child in enumerate(children):
            walk(child, prefix + step, index == len(children) - 1, False)

    for root in roots:
        walk(root, "", True, True)
    # Targets that are part of a loop of needs, or that nothing roots, still
    # deserve to be shown rather than silently dropped.
    for target in order:
        if target not in seen:
            walk(target, "", True, True)
    return "\n".join(lines)


def _verify(args, ink) -> int:
    buildfile, graph, journal, engine = _context(args)
    names = _selection(buildfile, args.targets)
    findings = verify_journal(graph, journal, names)
    checked = len(graph.order(names))

    if args.json:
        payload = {
            "checked": checked,
            "findings": [
                {"code": f.code, "target": f.target, "path": f.path, "detail": f.detail}
                for f in findings
            ],
            "alarming": sum(1 for f in findings if f.alarming),
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return EXIT_FAILED if any(f.alarming for f in findings) else EXIT_OK

    print(render_verify(findings, checked, ink))
    return EXIT_FAILED if any(f.alarming for f in findings) else EXIT_OK


def _clean(args, ink) -> int:
    buildfile, graph, journal, engine = _context(args)
    names = tuple(graph.buildfile.rules) if args.all else _selection(buildfile, args.targets)
    order = graph.order(names)

    root = os.path.realpath(graph.root)
    guard = root + os.sep
    removed: list[str] = []

    for target in order:
        rule = graph.buildfile.rules[target]
        for path in [rule.target] + ([rule.depfile] if rule.depfile else []):
            full = os.path.realpath(os.path.join(graph.root, path))
            if not full.startswith(guard):
                raise UsageError(
                    f"refusing to delete {path!r}: it resolves outside the project",
                    hint="a target path may not leave the directory tenon was pointed at",
                )
            if os.path.isdir(full):
                raise UsageError(f"refusing to delete {path!r}: it is a directory")
            if not os.path.exists(full):
                continue
            if args.dry_run:
                print(f"  would remove  {path}")
            else:
                os.remove(full)
                print(f"  removed       {path}")
            removed.append(path)

    if not args.dry_run:
        for target in order:
            journal.forget(target)
        if len(journal) == 0:
            journal.wipe()

    if not removed:
        print(ink.dim("  nothing to remove"))
    elif args.dry_run:
        print(f"  {len(removed)} files would go; nothing was touched")
    else:
        print(f"  {len(removed)} removed")
    return EXIT_OK


def _compact(args, ink) -> int:
    _, _, journal, _ = _context(args)
    before = len(journal)
    journal.save()
    noun = "target" if before == 1 else "targets"
    print(f"  journal compacted: {before} {noun}, one line each")
    return EXIT_OK


def _demo(args, ink) -> int:
    from .demo import run_demo

    return run_demo(keep=args.keep, ink=ink)


# ------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(newline="\n")
        except (AttributeError, ValueError):
            pass

    parser = _parser()
    if not argv:
        parser.print_help()
        return EXIT_USAGE
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return EXIT_USAGE

    ink = chooser(getattr(args, "color", "auto"))

    if args.command == "version":
        print(f"tenon {__version__}")
        return EXIT_OK

    handlers = {
        "build": _build,
        "plan": _plan,
        "why": _why,
        "graph": _graph,
        "verify": _verify,
        "clean": _clean,
        "compact": _compact,
        "demo": _demo,
    }
    try:
        return handlers[args.command](args, ink)
    except TenonError as problem:
        print(problem.render(), file=sys.stderr)
        return EXIT_USAGE
    except BrokenPipeError:
        return EXIT_OK
    except KeyboardInterrupt:
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
