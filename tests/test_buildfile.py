"""Reading build.tenon: what it accepts, and what it refuses to guess."""

from __future__ import annotations

import unittest

from tenon.buildfile import normalise, parse
from tenon.errors import BuildfileError

PLAIN = """\
# a comment on its own
target build/a.txt
  run   {python} tools/emit.py {out} {in}
  needs src/s.txt

target build/b.css
  run   {python} tools/cat.py {out} {in}
  needs styles/x.css styles/y.css
  env   MODE=fast LEVEL=2

phony all: build/a.txt build/b.css
default all
"""


class Reading(unittest.TestCase):
    def test_a_rule_carries_its_command_and_inputs(self):
        build = parse(PLAIN)
        rule = build.rules["build/a.txt"]
        self.assertEqual(rule.command, "{python} tools/emit.py {out} {in}")
        self.assertEqual(rule.needs, ("src/s.txt",))
        self.assertEqual(rule.line, 2)

    def test_needs_accumulate_across_lines(self):
        build = parse("target t\n  run x\n  needs a\n  needs b c\n")
        self.assertEqual(build.rules["t"].needs, ("a", "b", "c"))

    def test_env_is_read_as_pairs(self):
        build = parse(PLAIN)
        self.assertEqual(build.rules["build/b.css"].env_map, {"MODE": "fast", "LEVEL": "2"})

    def test_an_env_value_may_contain_an_equals_sign(self):
        build = parse("target t\n  run x\n  env Q=a=b\n")
        self.assertEqual(build.rules["t"].env_map["Q"], "a=b")

    def test_comments_and_blank_lines_are_ignored(self):
        build = parse("\n# hello\n\ntarget t\n  # inside\n  run x\n\n")
        self.assertEqual(list(build.rules), ["t"])

    def test_phony_and_default(self):
        build = parse(PLAIN)
        self.assertEqual(build.phony["all"], ("build/a.txt", "build/b.css"))
        self.assertEqual(build.default, ("all",))

    def test_roots_are_the_targets_nothing_else_needs(self):
        build = parse("target a\n  run x\ntarget b\n  run y\n  needs a\n")
        self.assertEqual(build.roots(), ("b",))

    def test_expand_turns_a_phony_name_into_its_targets(self):
        build = parse(PLAIN)
        self.assertEqual(build.expand("all"), ("build/a.txt", "build/b.css"))
        self.assertEqual(build.expand("build/a.txt"), ("build/a.txt",))

    def test_has_knows_both_kinds_of_name(self):
        build = parse(PLAIN)
        self.assertTrue(build.has("all"))
        self.assertTrue(build.has("build/a.txt"))
        self.assertFalse(build.has("build/z.txt"))


class Paths(unittest.TestCase):
    def test_backslashes_become_slashes(self):
        self.assertEqual(normalise("build\\a.txt"), "build/a.txt")

    def test_a_leading_dot_slash_is_dropped(self):
        self.assertEqual(normalise("./build/a.txt"), "build/a.txt")

    def test_a_dot_dot_that_stays_inside_is_resolved(self):
        self.assertEqual(normalise("build/../out/a.txt"), "out/a.txt")

    def test_an_absolute_path_is_refused(self):
        with self.assertRaises(ValueError):
            normalise("/etc/passwd")

    def test_a_windows_drive_is_refused(self):
        with self.assertRaises(ValueError):
            normalise("C:/Windows")

    def test_a_path_that_climbs_out_is_refused(self):
        with self.assertRaises(ValueError):
            normalise("../secrets")

    def test_a_target_path_is_normalised_too(self):
        build = parse("target ./build//a.txt\n  run x\n")
        self.assertEqual(list(build.rules), ["build/a.txt"])


class Refusals(unittest.TestCase):
    def check(self, text: str, fragment: str):
        with self.assertRaises(BuildfileError) as caught:
            parse(text)
        self.assertIn(fragment, caught.exception.message)
        return caught.exception

    def test_a_target_without_a_command(self):
        self.check("target a\n", "has nothing to run")

    def test_two_rules_for_one_file_name_the_first(self):
        problem = self.check("target a\n  run x\ntarget a\n  run y\n", "already built")
        self.assertIn("line 1", problem.message)

    def test_an_unknown_field_suggests_the_real_one(self):
        problem = self.check("target a\n  runs x\n", "not a target field")
        self.assertIn("did you mean 'run'", problem.hint)

    def test_an_unknown_word_suggests_a_keyword(self):
        problem = self.check("targt a\n  run x\n", "not something a build file says")
        self.assertIn("did you mean 'target'", problem.hint)

    def test_a_field_before_any_target_is_refused(self):
        self.check("  run x\n", "does not belong to a target")

    def test_a_top_level_field_is_told_to_indent(self):
        self.check("run x\n", "has to be indented")

    def test_two_run_lines_are_refused(self):
        self.check("target a\n  run x\n  run y\n", "already has a run line")

    def test_an_env_without_an_equals_is_refused(self):
        self.check("target a\n  run x\n  env MODE\n", "is not KEY=VALUE")

    def test_a_bad_env_name_is_refused(self):
        self.check("target a\n  run x\n  env 1MODE=fast\n", "environment variable name")

    def test_a_target_cannot_be_its_own_depfile(self):
        self.check("target a\n  run x\n  depfile a\n", "its own depfile")

    def test_a_phony_without_a_colon_is_refused(self):
        self.check("phony build/a.txt\n", "needs a colon")

    def test_a_phony_naming_nothing_is_refused(self):
        self.check("phony all:\n", "names nothing")

    def test_a_phony_pointing_at_no_target_is_refused(self):
        self.check("phony all: nope\n", "which no rule builds")

    def test_two_phonies_with_one_name(self):
        self.check("target a\n  run x\nphony p: a\nphony p: a\n", "declared twice")

    def test_a_phony_that_collides_with_a_target(self):
        self.check("target a\n  run x\nphony a: a\n", "collides with a target")

    def test_default_naming_something_unknown(self):
        self.check("default all\n", "neither a target nor a phony")

    def test_default_twice(self):
        self.check("target a\n  run x\ndefault a\ndefault a\n", "already set")

    def test_an_error_names_the_line_it_came_from(self):
        problem = self.check("\n\ntarget a\n  run x\n  bad field\n", "not a target field")
        self.assertTrue(problem.message.startswith("build.tenon:5:"), problem.message)


if __name__ == "__main__":
    unittest.main()
