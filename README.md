# tenon

**A build engine that never asks what time it is.**

`make` and everything descended from it decides whether a target is out of date
by comparing timestamps. Almost every strange thing people blame on `make`
comes from that one decision: a tree unpacked from an archive has old
timestamps and looks out of date; an editor that rewrites a file without
changing a byte makes it look out of date; a clock that moved backwards makes a
genuinely stale file look current.

`tenon` compares bytes. Every target carries a **fingerprint** — the hash of
its command, its environment, and the contents of every file it reads — and a
target is up to date only when that fingerprint and the files it left behind
both match what the last build wrote down. When `tenon` can prove a target is
current it skips it; when it cannot, it rebuilds.

The build gets two answers. `plan` gets three, because a forecast is allowed to
say *I don't know yet* — see [the three-answer forecast](#the-forecast-has-three-answers-not-two).

```
$ tenon -C examples/site build
  made  build/a.html
  made  build/b.html
  made  build/c.html
  made  build/style.css
  made  build/index.html
  5 built, 0 up to date, 1.30s

$ tenon -C examples/site build
  0 built, 5 up to date, 0.01s
```

---

## Contents

- [The sentence the journal writes](#the-sentence-the-journal-writes)
- [What it does](#what-it-does)
- [Requirements](#requirements)
- [Install and run](#install-and-run)
- [Usage](#usage)
- [The build file](#the-build-file)
- [What it will not do](#what-it-will-not-do)
- [How it decides](#how-it-decides)
- [Tests](#tests)
- [Layout](#layout)
- [License](#license)

---

## The sentence the journal writes

When a target finishes, `tenon` writes one line into `.tenon/journal`:

> *when I finished `build/a.html`, the command was `python tools/md2html.py
> build/a.html content/a.md`, the environment said `SITE=tenon`, the file I read
> hashed to `9f2c…`, and the file I wrote hashed to `41ab…`.*

The next run asks whether that sentence is still true. Command still the same?
Environment unchanged? Every input still hashing to what it did? The output on
disk still the one the build left behind? If all four hold, nothing the target
could observe has changed, so it is skipped.

Four things follow from making that the only rule:

**A moved timestamp is not a reason.** Touch every file in the tree and nothing
rebuilds, because no byte changed.

**An edited output is a reason.** If somebody hand-edits a build artifact, the
output hash no longer matches the record, and the target is rebuilt — the
journal is a claim about what is *on disk*, not about what should be.

**A rebuild that produces identical bytes stops the wave.** This is the part
that timestamp-based tools cannot do. If a target runs and its output comes out
byte for byte the way it was, every target downstream of it still matches its
own record, and none of them run. Change one page of a site, and the index that
includes it rebuilds only if the page actually changed.

**A build that is killed does not lose its work.** Each finished target is
appended to `.tenon/journal.log` and fsynced the moment it finishes, so a build
interrupted halfway leaves the completed part behind and the next run starts
where it stopped.

---

## What it does

Nine commands. Three exit codes: `0` it worked, `1` the build ran and something
failed, `2` the question could not be asked at all.

| command | what it answers |
| --- | --- |
| `tenon build [TARGET…]` | run whatever is out of date, in dependency order |
| `tenon plan [TARGET…]` | say what a build would do, without doing it |
| `tenon why PATH` | which targets read this file, and how far the worry spreads |
| `tenon graph [TARGET…]` | the dependency graph, as a tree or as Graphviz DOT |
| `tenon verify [TARGET…]` | check that each recorded output is still on disk unchanged |
| `tenon clean [TARGET…]` | delete the outputs and forget them (`-n` to look first) |
| `tenon compact` | fold the journal log into its snapshot |
| `tenon demo` | build a small project from nothing and show what changes when |
| `tenon version` | print the version |

Keeping "the build failed" (`1`) apart from "I could not start" (`2`) is the
difference between a script that retries and a script that stops.

### The forecast has three answers, not two

`plan` will not say a target is going to build when it does not know. A target
that has a reason of its own — never built, an edited output, a changed source
— **will build**. A target whose only problem is an input that is itself being
rebuilt **may build**: if that rebuild produces the bytes the journal recorded,
it is never reached.

```
$ printf junk > examples/site/build/c.html
$ tenon -C examples/site plan
  up to date  build/a.html
  up to date  build/b.html
  will build  build/c.html      build/c.html is not what the build left behind
  may build   build/index.html  depends on build/c.html, which is being rebuilt
  up to date  build/style.css

  5 targets: 1 to build, 1 may follow, 3 up to date
  a target that rebuilds to identical bytes stops the wave; the ones that
  may follow are only reached if their input comes out different
```

And when the build actually runs, `index.html` does not run — the page came
back identical. The forecast said *may*, and it meant it.

---

## Requirements

Python **3.10 or newer**. Nothing else: no `pip install` of a dependency, no
virtualenv, no build step, no compiler. The implementation imports nothing but
the standard library — `argparse`, `concurrent.futures`, `dataclasses`,
`difflib`, `hashlib`, `json`, `os`, `re`, `shlex`, `shutil`, `subprocess`,
`sys`, `tempfile`, `threading`, `time` and `typing` — and the test suite is
`unittest`.

It runs on Linux, macOS and Windows. Paths are normalised to forward slashes
internally, output is written with `\n` line endings everywhere, and the CI
matrix runs all three systems against four Python versions.

---

## Install and run

From a checkout, with nothing installed:

```bash
python run.py demo               # a five-target project, built and poked at
python run.py -C examples/site build
python run.py -C examples/site plan
```

As a command:

```bash
python -m pip install .
tenon build
```

Both entry points are the same code; `run.py` just puts the package on the path
first.

### The demo

`python run.py demo` writes a five-target site into a temporary directory and
then does five things to it. The point of the last one is the point of the whole
program.

```
  1. build everything
      5 built, 0 up to date

  2. build again, nothing touched
      every fingerprint still matches
      0 built, 5 up to date

  3. touch content/b.md: a new timestamp, the same bytes
      a timestamp is not a reason to do anything
      0 built, 5 up to date

  4. edit content/b.md: one more bullet
      b.html changes, so the index that includes it changes too
      2 built, 3 up to date

  5. overwrite build/a.html with nonsense
      a.html is rebuilt; the index is NOT, because the bytes came back the same
      1 built, 4 up to date
```

Step 5 is the one a timestamp-based tool cannot get right. Somebody scribbles on
an output file. Its record no longer describes it, so it is rebuilt. But the
rebuild produces exactly the bytes that were there before, so the page that
includes it still matches its own record, and is not rebuilt at all.

`--keep DIR` writes the project to `DIR` and leaves it there instead of cleaning
up, which is how `examples/site` in this repository was made.

---

## Usage

### Building

```
$ tenon -C examples/site build -v
  run   build/a.html  (never built)
        build/a.html  258 ms
  run   build/b.html  (never built)
        build/b.html  255 ms
  …
  5 built, 0 up to date, 1.32s
```

`-v` says why each target ran or did not. `-j N` runs up to N commands at once.
`--json` produces a machine-readable report and sends progress to stderr.

### Asking why

```
$ tenon -C examples/site why content/b.md
content/b.md is read by 1 target directly, 2 in all

  build/b.html      up to date
    build/index.html  up to date
```

Change one byte of `content/b.md` and the same command reports both as
`will build` with the reason attached — before anything runs.

### Looking at the shape

```
$ tenon -C examples/site graph
build/index.html  ← templates/page.html
├─ build/a.html  ← content/a.md
├─ build/b.html  ← content/b.md
└─ build/c.html  ← content/c.md
build/style.css  ← styles/base.css, styles/extra.css
```

`--dot` emits Graphviz instead, if you would rather look at it than read it.

### Checking the record

`verify` does not build anything and does not ask "may I skip this?". It asks
"is the record honest?" — every recorded output still on disk, still the same
bytes.

```
$ printf junk > examples/site/build/c.html
$ tenon -C examples/site verify
  modified  build/c.html
            changed after the build wrote it, so the record no longer describes it

  1 record out of 5 no longer describes the disk
  a build would fix these; nothing here is a reason to panic
```

Exit code `1`, so it can sit in CI.

### Cleaning

```
$ tenon -C examples/site clean -n
  would remove  build/a.html
  would remove  build/b.html
  would remove  build/c.html
  would remove  build/index.html
  would remove  build/style.css
  5 files would go; nothing was touched
```

`clean` only ever deletes declared targets, and refuses if a target resolves
outside the project directory. It will not remove a directory or anything it
was not told it built.

### Something went wrong

```
$ tenon build
graph: these targets need each other: out/a.txt -> out/b.txt -> out/a.txt
  each arrow is a 'needs' entry
  hint: a build graph has to be acyclic; break the loop
```

```
$ tenon build
graph: 'out/a.txt' needs 'src/gone.txt', which nothing builds
  declared at line 1; paths are relative to the project root
  hint: add a 'target' block for it, or fix the path
```

Both exit `2` — the build never started. A command that fails exits `1`, and a
target that needed it is reported as *blocked* rather than as a second failure.

---

## The build file

A rule is a head line plus the fields that belong to it, two spaces in.

```
# Two rules out of five, abridged.  One rule per output, one command per rule.
target build/a.html
  run   {python} tools/md2html.py {out} {in}
  needs content/a.md
  env   SITE=tenon

target build/index.html
  run   {python} tools/page.py {out} {in}
  needs templates/page.html build/a.html

phony all: build/a.html build/index.html
default all
```

| field | meaning |
| --- | --- |
| `target PATH` | the file this rule produces. One rule, one output. |
| `run COMMAND` | what to run. Executed by the shell, with the project root as the working directory. |
| `needs PATH…` | what the command reads. May repeat. A path that has its own rule is a dependency; one that exists on disk is a source; one that does neither is an error. |
| `env KEY=VALUE` | extra environment for the command, and part of the fingerprint. May repeat. |
| `depfile PATH` | a file the command writes, listing inputs it discovered while running. |
| `phony NAME: TARGET…` | a name that stands for several targets. |
| `default NAME…` | what a bare `build` builds. Without it, the targets nothing else needs. |

### Placeholders

| written | becomes |
| --- | --- |
| `{out}` | the target path |
| `{in}` | the declared inputs, in the order they were written, space separated |
| `{python}` | the interpreter running `tenon` |

`{in}` deliberately does not include discovered dependencies. Those are only
known *after* the command has run, so a command that mentioned them would be a
different command on the second build than on the first, and every target would
rebuild forever.

Braces that are not placeholders are left alone, so `awk '{print $1}'` works.

### Dependencies the file does not know about

A command can read files nobody declared. `depfile` is how it says so
afterwards:

```
target out/report.txt
  run     {python} tools/derive.py {out} {in}
  needs   data/main.txt
  depfile out/report.d
```

`examples/deps` is a complete example. `data/main.txt` contains the line
`include: data/extra.txt`; the command follows it, and writes a depfile naming
both files. From then on, editing `data/extra.txt` is enough to make the report
rebuild:

```
$ tenon -C examples/deps build -v
  run   out/report.txt  (data/extra.txt changed)
        out/report.txt  255 ms
  1 built, 0 up to date, 0.26s
```

The subtle part is *which* fingerprint gets written down. The command ran
because a declared input changed; while running it discovered one more; the
fingerprint that goes into the journal is computed **after** the discovery, so
it includes everything the build actually read. If it were computed before, the
next run would never match it and the target would build forever.

---

## What it will not do

A tool that hides its limits is a tool that will surprise you at a bad moment.
These are deliberate.

**It does not hash the ambient environment.** Only `env` lines in the build file
are part of the fingerprint. The rest of the environment is inherited, because
a build that cannot see `PATH` cannot find its compiler — but `export CFLAGS=…`
on the command line will not invalidate anything.

**Discovered dependencies come from the previous run.** If a source gains a new
dependency in a way that does not change the source, nothing notices. In
practice the source *did* change — that is what introduced the dependency — so
the rebuild happens and the new depfile is picked up. The hole is real but
narrow.

**One command, one output.** Multi-output commands exist. Supporting them means
deciding which output owns the rule when two disagree, and there is no good
answer to that. Write two rules.

**It hashes the bytes, every time.** There is no "the size and mtime are the
same, so the hash must be too" shortcut, because that shortcut is the bug this
program exists to avoid. On a tree with gigabytes of inputs this is slower than
asking a timestamp. That is what the guarantee costs.

**No sandbox, no remote cache, no distcc.** Commands run as you, with the
project root as their working directory, and can do whatever you could do.

---

## How it decides

![architecture](docs/architecture.svg)

The engine walks the graph in dependency order. For each target it waits until
everything it needs is finished, and only then decides — because a target's
inputs may have changed while it waited. Deciding up front would mean judging
the last target by bytes that no longer exist.

Results from a clean run, on the machine this was written on:

```
$ python examples/bench.py 40
  41 targets, 40 sources

  what was done                        ran   seconds
  -----------------------------------  ----  -------
  cold build, one job                   41    10.56
  build again, nothing changed           0     0.07
  one source edited                      2     0.60
  rebuilt from scratch, eight jobs      41     2.31
```

```
$ python examples/bench.py 120
  121 targets, 120 sources

  cold build, one job                  121    30.89
  build again, nothing changed           0     0.20
  one source edited                      2     0.79
  rebuilt from scratch, eight jobs     121     6.25
```

Read the middle two rows, not the first. A cold build is dominated by starting
a Python interpreter 121 times, which says nothing about the engine. What says
something is that a warm pass over 121 targets takes 0.20 s — about 1.6 ms per
target to hash its inputs and outputs and compare them with the journal — and
that editing one source out of 120 starts exactly two commands: the page, and
the target that gathers all the pages. It does not matter how big the rest of
the tree is.

The last row is the same work spread over eight jobs, 4.9× faster, which is
about what you get when each command spends most of its life in interpreter
startup.

---

## Tests

```bash
python run_tests.py          # 157 tests
python run_tests.py -v
python run_demos.py          # the demo, checked against what it claims
```

**157 tests in 9 files.** They are not smoke tests:

| file | tests | what it covers |
| --- | --- | --- |
| `test_buildfile.py` | 34 | parsing, path normalisation, and every way a rule can be malformed |
| `test_engine.py` | 32 | the four questions a fingerprint asks, and the wave that stops |
| `test_cli.py` | 27 | nine verbs, three exit codes, and that `--color` works on either side of the verb |
| `test_graph.py` | 16 | edges, order, cycles, missing inputs, directories in `needs` |
| `test_digest.py` | 12 | hashing, and that `("ab","c")` and `("a","bc")` are not the same field list |
| `test_journal.py` | 11 | snapshot versus log, replay, a journal from the future |
| `test_plan.py` | 10 | the three-answer forecast, and impact depth |
| `test_verify.py` | 9 | modified, missing, orphan, never-built |
| `test_demo.py` | 6 | that the demo's printed numbers are the numbers it actually got |

The cases worth reading are in `test_engine.py`: a new timestamp is not a
reason; new bytes are; a different command is; a different environment is; an
edited output is; a rebuild that restores the same bytes does not propagate;
work finished before a failure is kept and the next run does not redo it.

---

## Layout

```
tenon/
├── tenon/
│   ├── __init__.py      the public surface: parse, build a graph, ask, run
│   ├── errors.py        failures meant to be read: message, note, hint
│   ├── digest.py        hashing, and the length-prefixed fingerprint builder
│   ├── buildfile.py     reading build.tenon
│   ├── graph.py         targets, edges, order, cycles
│   ├── journal.py       the snapshot and the log that survives a kill
│   ├── engine.py        the one comparison, and running what it condemns
│   ├── plan.py          forecasts and impact, said before anything runs
│   ├── verify.py        the record against the disk
│   ├── ink.py           colour, applied at the edges only
│   ├── demo.py          a project built from nothing, and five things done to it
│   └── cli.py           nine verbs, three exit codes
├── tests/               9 files, 1,370 lines, 157 tests
├── examples/
│   ├── site/            a five-target static site
│   ├── deps/            a rule that discovers what it reads
│   └── bench.py         a synthetic project, timed cold, warm, and after an edit
├── docs/architecture.svg
├── run.py               run from a checkout
├── run_tests.py
├── run_demos.py
└── pyproject.toml
```

12 modules, 2,369 lines. No file is over 500 lines.

---

## License

MIT. See [LICENSE](LICENSE).
