"""What the engine runs, and -- more importantly -- what it refuses to run.

Almost every test here is the same question asked in a different costume: is
the sentence in the journal still true?  The interesting ones are the cases
where a timestamp-based tool gets it wrong in both directions.
"""

from __future__ import annotations

import unittest

from tests.support import COPY, EMIT, Project

CHAIN = """\
target out/a.txt
  run {python} tools/copy.py {out} {in}
  needs src/s.txt

target out/b.txt
  run {python} tools/copy.py {out} {in}
  needs out/a.txt
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.addCleanup(self.p.clean_up)
        self.p.write("tools/emit.py", EMIT)
        self.p.write("tools/copy.py", COPY)
        self.p.write("src/s.txt", "s\n")

    def chain(self):
        self.p.write("build.tenon", CHAIN)


class TheFirstBuild(Base):
    def test_it_runs_everything(self):
        self.chain()
        result = self.p.build()
        self.assertTrue(result.ok)
        self.assertEqual(sorted(result.ran), ["out/a.txt", "out/b.txt"])
        self.assertEqual(result.skipped, [])

    def test_the_outputs_are_there(self):
        self.chain()
        self.p.build()
        self.assertEqual(self.p.read("out/a.txt"), "S\n")
        self.assertEqual(self.p.read("out/b.txt"), "S\n")

    def test_a_second_build_runs_nothing(self):
        self.chain()
        self.p.build()
        again = self.p.build()
        self.assertEqual(again.ran, [])
        self.assertEqual(sorted(again.skipped), ["out/a.txt", "out/b.txt"])

    def test_an_unbuilt_target_says_so(self):
        self.chain()
        self.assertEqual(str(self.p.status("out/a.txt").reason), "never built")


class WhatCountsAsAReason(Base):
    def test_a_new_timestamp_is_not_a_reason(self):
        self.chain()
        self.p.build()
        self.p.touch("src/s.txt")
        self.assertEqual(self.p.build().ran, [])

    def test_a_new_timestamp_on_an_output_is_not_a_reason_either(self):
        self.chain()
        self.p.build()
        self.p.touch("out/a.txt")
        self.assertEqual(self.p.build().ran, [])

    def test_new_bytes_in_an_input_are_a_reason(self):
        self.chain()
        self.p.build()
        self.p.write("src/s.txt", "t\n")
        state = self.p.status("out/a.txt")
        self.assertFalse(state.clean)
        self.assertEqual(state.reason.code, "inputs")
        self.assertEqual(state.reason.detail, ("src/s.txt",))

    def test_a_different_command_is_a_reason(self):
        self.p.write(
            "build.tenon",
            "target out/a.txt\n  run {python} tools/emit.py {out} one\n  needs src/s.txt\n",
        )
        self.p.build()
        self.p.write(
            "build.tenon",
            "target out/a.txt\n  run {python} tools/emit.py {out} two\n  needs src/s.txt\n",
        )
        self.assertEqual(self.p.status("out/a.txt").reason.code, "command")

    def test_a_different_environment_is_a_reason(self):
        self.p.write("build.tenon", CHAIN + "  env MODE=fast\n")
        self.p.build()
        self.p.write("build.tenon", CHAIN + "  env MODE=slow\n")
        self.assertEqual(self.p.status("out/b.txt").reason.code, "env")

    def test_editing_an_output_is_a_reason(self):
        self.chain()
        self.p.build()
        self.p.write("out/a.txt", "nonsense\n")
        state = self.p.status("out/a.txt")
        self.assertEqual(state.reason.code, "outputs")
        self.assertEqual(state.reason.detail, ("out/a.txt",))

    def test_deleting_an_output_is_a_reason(self):
        self.chain()
        self.p.build()
        self.p.remove("out/a.txt")
        self.assertEqual(self.p.status("out/a.txt").reason.code, "outputs")

    def test_a_changed_input_is_named_in_the_report(self):
        self.chain()
        self.p.build()
        self.p.write("src/s.txt", "t\n")
        self.assertEqual(str(self.p.status("out/a.txt").reason), "src/s.txt changed")


class HowFarAWaveTravels(Base):
    def test_an_input_change_reaches_everything_downstream(self):
        self.chain()
        self.p.build()
        self.p.write("src/s.txt", "t\n")
        result = self.p.build()
        self.assertEqual(sorted(result.ran), ["out/a.txt", "out/b.txt"])

    def test_a_rebuild_that_restores_the_same_bytes_stops_where_it_started(self):
        # Somebody scribbles on a build output.  The output is rebuilt; the
        # page that consumes it is not, because the bytes came back identical.
        self.chain()
        self.p.build()
        self.p.write("out/a.txt", "scribble\n")
        result = self.p.build()
        self.assertEqual(result.ran, ["out/a.txt"])
        self.assertEqual(result.skipped, ["out/b.txt"])

    def test_the_forecast_says_maybe_rather_than_yes(self):
        self.chain()
        self.p.build()
        self.p.write("out/a.txt", "scribble\n")
        states = {s.target: s for s in self.p.forecast()}
        self.assertEqual(states["out/a.txt"].reason.code, "outputs")
        self.assertEqual(states["out/b.txt"].reason.code, "contingent")
        self.assertIn("out/a.txt", str(states["out/b.txt"].reason))

    def test_an_input_change_is_a_maybe_too(self):
        self.chain()
        self.p.build()
        self.p.write("src/s.txt", "t\n")
        states = {s.target: s for s in self.p.forecast()}
        self.assertEqual(states["out/a.txt"].reason.code, "inputs")
        self.assertEqual(states["out/b.txt"].reason.code, "contingent")


class WhenACommandFails(Base):
    def setUp(self):
        super().setUp()
        self.p.write("tools/boom.py", "import sys\nsys.exit(7)\n")
        self.p.write(
            "build.tenon",
            "target out/a.txt\n  run {python} tools/boom.py {out}\n  needs src/s.txt\n"
            "target out/b.txt\n  run {python} tools/copy.py {out} {in}\n  needs out/a.txt\n",
        )

    def test_the_run_is_a_failure_and_says_the_status(self):
        result = self.p.build()
        self.assertFalse(result.ok)
        failure = result.failures[0]
        self.assertEqual(failure.target, "out/a.txt")
        self.assertFalse(failure.blocked)
        self.assertEqual(failure.status, 7)

    def test_the_target_that_needed_it_is_blocked_not_run(self):
        result = self.p.build()
        blocked = [f for f in result.failures if f.blocked]
        self.assertEqual([f.target for f in blocked], ["out/b.txt"])
        self.assertFalse(self.p.exists("out/b.txt"))

    def test_a_failed_target_is_not_written_down(self):
        self.p.build()
        self.assertNotIn("out/a.txt", self.p.journal())

    def test_work_that_finished_before_the_failure_is_kept(self):
        self.p.write(
            "build.tenon",
            "target out/x.txt\n  run {python} tools/emit.py {out} fine\n  needs src/s.txt\n"
            "target out/a.txt\n  run {python} tools/boom.py {out}\n  needs src/s.txt\n",
        )
        self.p.build()
        self.assertIn("out/x.txt", self.p.journal())
        # ... and the next run only has to do the part that failed.
        self.p.write(
            "build.tenon",
            "target out/x.txt\n  run {python} tools/emit.py {out} fine\n  needs src/s.txt\n"
            "target out/a.txt\n  run {python} tools/emit.py {out} ok\n  needs src/s.txt\n",
        )
        result = self.p.build()
        self.assertEqual(result.ran, ["out/a.txt"])


class DiscoveredDependencies(Base):
    def setUp(self):
        super().setUp()
        self.p.write(
            "tools/derive.py",
            "import sys, os\n"
            "out, main = sys.argv[1], sys.argv[2]\n"
            "text = open(main, encoding='utf-8').read()\n"
            "deps = [main]\n"
            "body = [text]\n"
            "for line in text.splitlines():\n"
            "    if line.startswith('include:'):\n"
            "        extra = line.split(':', 1)[1].strip()\n"
            "        deps.append(extra)\n"
            "        body.append(open(extra, encoding='utf-8').read())\n"
            "os.makedirs(os.path.dirname(out), exist_ok=True)\n"
            "open(out, 'w', encoding='utf-8', newline='\\n').write('\\n'.join(body))\n"
            "open(out.replace('.txt', '.d'), 'w', encoding='utf-8', newline='\\n').write(\n"
            "    out + ': ' + ' '.join(deps) + '\\n')\n",
        )
        self.p.write("data/main.txt", "top\ninclude: data/extra.txt\n")
        self.p.write("data/extra.txt", "extra\n")
        self.p.write(
            "build.tenon",
            "target out/report.txt\n"
            "  run {python} tools/derive.py {out} {in}\n"
            "  needs data/main.txt\n"
            "  depfile out/report.d\n",
        )

    def test_the_depfile_is_read_and_remembered(self):
        self.p.build()
        entry = self.p.journal().get("out/report.txt")
        self.assertEqual(entry.discovered, ("data/extra.txt",))
        self.assertIn("data/extra.txt", entry.inputs)

    def test_a_discovered_file_is_a_reason_when_it_changes(self):
        self.p.build()
        self.p.write("data/extra.txt", "edited\n")
        state = self.p.status("out/report.txt")
        self.assertEqual(state.reason.code, "inputs")
        self.assertIn("data/extra.txt", state.reason.detail)

    def test_the_journal_still_matches_after_a_depfile_run(self):
        # The fingerprint has to be the one computed *after* the command said
        # what it had read, or every build would run the command again.
        self.p.build()
        self.assertEqual(self.p.build().ran, [])

    def test_switching_to_a_different_dependency_is_picked_up(self):
        self.p.build()
        self.p.write("data/other.txt", "other\n")
        self.p.write("data/main.txt", "top\ninclude: data/other.txt\n")
        self.p.build()
        self.assertIn("data/other.txt", self.p.journal().get("out/report.txt").discovered)
        # And the old dependency no longer matters.
        self.p.write("data/extra.txt", "irrelevant now\n")
        self.assertEqual(self.p.build().ran, [])

    def test_a_depfile_the_command_never_wrote_is_only_a_note(self):
        self.p.write(
            "build.tenon",
            "target out/report.txt\n"
            "  run {python} tools/emit.py {out} nothing-to-see\n"
            "  needs data/main.txt\n"
            "  depfile out/report.d\n",
        )
        result = self.p.build()
        self.assertTrue(result.ok)
        self.assertEqual(result.ran, ["out/report.txt"])
        self.assertEqual(self.p.build().ran, [])

    def test_a_depfile_that_points_outside_the_project_is_refused(self):
        from tenon import TenonError

        self.p.write(
            "tools/escape.py",
            "import os, sys\n"
            "out = sys.argv[1]\n"
            "os.makedirs(os.path.dirname(out), exist_ok=True)\n"
            "open(out, 'w', encoding='utf-8', newline='\\n').write('x')\n"
            "open(out.replace('.txt', '.d'), 'w', encoding='utf-8', newline='\\n').write(\n"
            "    out + ': ../escape.txt\\n')\n",
        )
        self.p.write(
            "build.tenon",
            "target out/x.txt\n"
            "  run {python} tools/escape.py {out}\n"
            "  needs src/s.txt\n"
            "  depfile out/x.d\n",
        )
        with self.assertRaises(TenonError) as caught:
            self.p.build()
        self.assertIn("climbs out of the project", caught.exception.message)


class Parallel(Base):
    def test_more_jobs_build_the_same_thing(self):
        self.p.write(
            "build.tenon",
            "".join(
                f"target out/t{i}.txt\n"
                f"  run {{python}} tools/emit.py {{out}} {i}\n"
                "  needs src/s.txt\n"
                for i in range(6)
            ),
        )
        result = self.p.build(jobs=4)
        self.assertTrue(result.ok)
        self.assertEqual(len(result.ran), 6)
        for i in range(6):
            self.assertEqual(self.p.read(f"out/t{i}.txt"), f"{i}\n")

    def test_a_second_parallel_build_runs_nothing(self):
        self.p.write(
            "build.tenon",
            "".join(
                f"target out/t{i}.txt\n"
                f"  run {{python}} tools/emit.py {{out}} {i}\n"
                "  needs src/s.txt\n"
                for i in range(4)
            ),
        )
        self.p.build(jobs=4)
        self.assertEqual(self.p.build(jobs=4).ran, [])


class Expanding(unittest.TestCase):
    def test_in_is_the_declared_inputs_in_order(self):
        from tenon.buildfile import parse
        from tenon.engine import expand

        rule = parse("target o\n  run cmd {in}\n  needs b a\n").rules["o"]
        self.assertEqual(expand(rule, "PY"), "cmd b a")

    def test_out_is_the_target(self):
        from tenon.buildfile import parse
        from tenon.engine import expand

        rule = parse("target out/x.txt\n  run cmd {out}\n").rules["out/x.txt"]
        self.assertEqual(expand(rule, "PY"), "cmd out/x.txt")

    def test_python_is_the_interpreter(self):
        from tenon.buildfile import parse
        from tenon.engine import expand

        rule = parse("target o\n  run {python} go.py\n").rules["o"]
        self.assertEqual(expand(rule, "PY"), "PY go.py")

    def test_braces_that_are_not_placeholders_are_left_alone(self):
        from tenon.buildfile import parse
        from tenon.engine import expand

        rule = parse("target o\n  run awk '{print $1}' x.txt\n").rules["o"]
        self.assertEqual(expand(rule, "PY"), "awk '{print $1}' x.txt")


if __name__ == "__main__":
    unittest.main()
