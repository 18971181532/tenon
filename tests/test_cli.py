"""The command line: nine verbs and three exit codes."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from tenon.cli import main
from tests.support import COPY, EMIT, Project

BUILD = """\
target out/a.txt
  run {python} tools/copy.py {out} {in}
  needs src/s.txt

target out/b.txt
  run {python} tools/copy.py {out} {in}
  needs out/a.txt
"""


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.addCleanup(self.p.clean_up)
        self.p.write("tools/emit.py", EMIT)
        self.p.write("tools/copy.py", COPY)
        self.p.write("tools/boom.py", "import sys\nsys.exit(3)\n")
        self.p.write("src/s.txt", "s\n")
        self.p.write("build.tenon", BUILD)

    def at(self, *argv: str) -> tuple[int, str, str]:
        return run("-C", self.p.root, "--color", "never", *argv)


class Basics(Base):
    def test_version_prints_one_line(self):
        code, out, _ = self.at("version")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("tenon "))
        self.assertEqual(len(out.splitlines()), 1)

    def test_no_arguments_prints_help_and_says_so(self):
        code, out, _ = run()
        self.assertEqual(code, 2)
        self.assertIn("usage", out)

    def test_a_missing_build_file_is_a_usage_error(self):
        code, _, err = self.at("build")
        self.assertEqual(code, 0)
        empty = Project()
        self.addCleanup(empty.clean_up)
        code, _, err = run("-C", empty.root, "build")
        self.assertEqual(code, 2)
        self.assertIn("no build.tenon", err)

    def test_an_unknown_target_is_a_usage_error(self):
        code, _, err = self.at("build", "out/nope.txt")
        self.assertEqual(code, 2)
        self.assertIn("out/nope.txt", err)


class Building(Base):
    def test_a_build_then_a_quiet_build(self):
        code, out, _ = self.at("build")
        self.assertEqual(code, 0)
        self.assertIn("2 built", out)

        code, out, _ = self.at("build")
        self.assertEqual(code, 0)
        self.assertIn("0 built", out)
        self.assertIn("2 up to date", out)

    def test_a_failing_command_exits_one(self):
        self.p.write("build.tenon", "target out/a.txt\n  run {python} tools/boom.py\n  needs src/s.txt\n")
        code, out, _ = self.at("build")
        self.assertEqual(code, 1)
        self.assertIn("failed", out)

    def test_a_blocked_target_is_counted_apart_from_a_failure(self):
        self.p.write(
            "build.tenon",
            "target out/a.txt\n  run {python} tools/boom.py\n  needs src/s.txt\n"
            "target out/b.txt\n  run {python} tools/copy.py {out} {in}\n  needs out/a.txt\n",
        )
        code, out, _ = self.at("build")
        self.assertEqual(code, 1)
        self.assertIn("1 failed, 1 blocked", out)

    def test_quiet_says_nothing_on_success(self):
        code, out, _ = self.at("build", "-q")
        self.assertEqual(code, 0)
        self.assertEqual(out, "")

    def test_quiet_still_reports_a_failure(self):
        # A build that exits 1 having printed nothing is a build nobody can
        # debug, so --quiet only silences the targets that worked.
        self.p.write("build.tenon", "target out/a.txt\n  run {python} tools/boom.py\n  needs src/s.txt\n")
        code, out, _ = self.at("build", "-q")
        self.assertEqual(code, 1)
        self.assertIn("failed", out)

    def test_json_reports_what_ran(self):
        code, out, _ = self.at("build", "--json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertEqual(sorted(payload["ran"]), ["out/a.txt", "out/b.txt"])

    def test_a_named_target_builds_only_that_one(self):
        code, out, _ = self.at("build", "out/a.txt")
        self.assertEqual(code, 0)
        self.assertIn("1 built", out)
        self.assertFalse(self.p.exists("out/b.txt"))


class Reporting(Base):
    def test_plan_before_a_build_names_everything(self):
        code, out, _ = self.at("plan")
        self.assertEqual(code, 0)
        self.assertIn("2 to build", out)

    def test_plan_json_is_machine_readable(self):
        code, out, _ = self.at("plan", "--json")
        payload = json.loads(out)
        self.assertEqual(payload["to_build"], 2)
        self.assertEqual(payload["targets"][0]["verdict"], "dirty")

    def test_why_json_lists_the_chain(self):
        self.at("build")
        code, out, _ = self.at("why", "src/s.txt", "--json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual([item["target"] for item in payload["impacts"]], ["out/a.txt", "out/b.txt"])

    def test_why_on_a_file_nothing_reads_is_a_usage_error(self):
        code, _, err = self.at("why", "src/nothing.txt")
        self.assertEqual(code, 2)
        self.assertIn("nothing in this build reads", err)

    def test_graph_dot_is_graphviz(self):
        code, out, _ = self.at("graph", "--dot")
        self.assertEqual(code, 0)
        self.assertIn("digraph tenon", out)
        self.assertIn('"out/a.txt" -> "out/b.txt"', out)

    def test_graph_tree_shows_what_a_target_reads(self):
        code, out, _ = self.at("graph")
        self.assertEqual(code, 0)
        self.assertIn("out/b.txt", out)

    def test_verify_passes_on_a_fresh_build(self):
        self.at("build")
        code, out, _ = self.at("verify")
        self.assertEqual(code, 0)
        self.assertIn("agrees with the disk", out)

    def test_verify_fails_when_an_output_was_edited(self):
        self.at("build")
        self.p.write("out/a.txt", "edited\n")
        code, out, _ = self.at("verify")
        self.assertEqual(code, 1)
        self.assertIn("modified", out)


class Cleaning(Base):
    def test_a_dry_run_removes_nothing(self):
        self.at("build")
        code, out, _ = self.at("clean", "-n")
        self.assertEqual(code, 0)
        self.assertIn("would remove", out)
        self.assertTrue(self.p.exists("out/a.txt"))

    def test_clean_removes_the_outputs_and_forgets_them(self):
        self.at("build")
        code, _, _ = self.at("clean")
        self.assertEqual(code, 0)
        self.assertFalse(self.p.exists("out/a.txt"))
        self.assertFalse(self.p.exists("out/b.txt"))
        self.assertEqual(len(self.p.journal()), 0)

    def test_after_cleaning_a_build_starts_over(self):
        self.at("build")
        self.at("clean")
        code, out, _ = self.at("build")
        self.assertIn("2 built", out)


class Options(Base):
    def test_colour_can_be_asked_for_before_the_verb(self):
        code, out, _ = run("-C", self.p.root, "--color", "always", "plan")
        self.assertEqual(code, 0)
        self.assertIn("\033[", out)

    def test_colour_can_be_asked_for_after_the_verb(self):
        code, out, _ = run("-C", self.p.root, "plan", "--color", "always")
        self.assertEqual(code, 0)
        self.assertIn("\033[", out)

    def test_never_means_never(self):
        code, out, _ = self.at("plan")
        self.assertNotIn("\033[", out)

    def test_the_directory_option_is_where_it_says_it_is(self):
        code, out, _ = self.at("plan")
        self.assertEqual(code, 0)
        self.assertIn("out/a.txt", out)

    def test_compact_reports_what_it_folded(self):
        self.at("build")
        code, out, _ = self.at("compact")
        self.assertEqual(code, 0)
        self.assertIn("2 targets", out)


if __name__ == "__main__":
    unittest.main()
