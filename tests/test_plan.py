"""Forecasts and impact, the two things said before anything runs."""

from __future__ import annotations

import unittest

from tenon.ink import Ink
from tenon.plan import impact, render_impact, render_plan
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
        self.p.write("build.tenon", CHAIN)
        self.ink = Ink(False)


class Impact(Base):
    def test_a_source_points_at_the_targets_that_read_it(self):
        found = impact(self.p.graph(), "src/s.txt")
        self.assertEqual([item.target for item in found], ["out/a.txt", "out/b.txt"])
        self.assertEqual([item.depth for item in found], [1, 2])

    def test_a_target_points_at_itself_and_downstream(self):
        found = impact(self.p.graph(), "out/a.txt")
        self.assertEqual([item.target for item in found], ["out/a.txt", "out/b.txt"])
        self.assertEqual([item.depth for item in found], [0, 1])

    def test_a_file_nobody_reads_has_no_impact(self):
        self.assertEqual(impact(self.p.graph(), "src/other.txt"), [])

    def test_the_chain_is_printed_with_indentation(self):
        graph = self.p.graph()
        found = impact(graph, "src/s.txt")
        text = render_impact(graph, "src/s.txt", found, self.p.engine(), self.ink)
        self.assertIn("read by 1 target directly, 2 in all", text)
        self.assertIn("out/a.txt", text)
        self.assertIn("  out/b.txt", text)

    def test_a_target_says_how_many_depend_on_it(self):
        graph = self.p.graph()
        found = impact(graph, "out/a.txt")
        text = render_impact(graph, "out/a.txt", found, self.p.engine(), self.ink)
        self.assertIn("1 target depends on it", text)

    def test_nothing_reading_a_file_says_so(self):
        graph = self.p.graph()
        self.assertEqual(render_impact(graph, "src/x.txt", [], self.p.engine(), self.ink), "nothing reads src/x.txt")

    def test_a_downstream_target_says_may_rather_than_will(self):
        # The page is dirty on its own account; what reads the page is not
        # necessarily dirty, because the page may rebuild to the same bytes.
        self.p.build()
        self.p.write("out/a.txt", "scribble\n")
        graph = self.p.graph()
        found = impact(graph, "src/s.txt")
        text = render_impact(graph, "src/s.txt", found, self.p.engine(), self.ink)
        self.assertIn("will build", text)
        self.assertIn("may build", text)


class Forecast(Base):
    def test_a_fresh_project_says_everything_will_build(self):
        states = self.p.forecast()
        self.assertTrue(all(state.reason.code == "never" for state in states))

    def test_after_a_build_everything_is_clean(self):
        self.p.build()
        self.assertTrue(all(state.clean for state in self.p.forecast()))

    def test_the_plan_names_the_reason(self):
        self.p.build()
        self.p.write("src/s.txt", "t\n")
        text = render_plan(self.p.forecast(), self.ink)
        self.assertIn("will build", text)
        self.assertIn("src/s.txt changed", text)
        self.assertIn("may build", text)


if __name__ == "__main__":
    unittest.main()
