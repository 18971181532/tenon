"""Checking the record against the disk, which is not the same as building."""

from __future__ import annotations

import unittest

from tenon.ink import Ink
from tenon.verify import render, verify
from tests.support import COPY, EMIT, Project

CHAIN = """\
target out/a.txt
  run {python} tools/copy.py {out} {in}
  needs src/s.txt
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.addCleanup(self.p.clean_up)
        self.p.write("tools/emit.py", EMIT)
        self.p.write("tools/copy.py", COPY)
        self.p.write("src/s.txt", "s\n")
        self.p.write("build.tenon", CHAIN)

    def check(self):
        graph = self.p.graph()
        return verify(graph, self.p.journal(), graph.roots())


class Findings(Base):
    def test_a_fresh_project_reports_everything_as_unbuilt(self):
        found = self.check()
        self.assertEqual([f.code for f in found], ["unbuilt"])
        self.assertFalse(any(f.alarming for f in found))

    def test_after_a_build_the_record_agrees(self):
        self.p.build()
        self.assertEqual(self.check(), [])

    def test_an_edited_output_is_alarming(self):
        self.p.build()
        self.p.write("out/a.txt", "different\n")
        found = self.check()
        self.assertEqual([f.code for f in found], ["modified"])
        self.assertTrue(found[0].alarming)

    def test_a_deleted_output_is_alarming(self):
        self.p.build()
        self.p.remove("out/a.txt")
        found = self.check()
        self.assertEqual([f.code for f in found], ["missing"])

    def test_a_target_the_build_file_dropped_is_an_orphan(self):
        self.p.build()
        self.p.write("build.tenon", CHAIN + "\ntarget out/gone.txt\n  run true\n")
        self.p.build()
        self.p.write("build.tenon", CHAIN)
        found = self.check()
        self.assertEqual([f.code for f in found], ["orphan"])
        self.assertFalse(found[0].alarming)


class Report(Base):
    def test_a_clean_run_says_so_in_one_line(self):
        self.p.build()
        text = render(self.check(), 1, Ink(False))
        self.assertIn("the journal agrees with the disk", text)
        self.assertIn("1 target checked", text)

    def test_the_count_is_plural_when_it_should_be(self):
        self.p.build()
        text = render(self.check(), 4, Ink(False))
        self.assertIn("4 targets checked", text)

    def test_alarming_findings_come_first(self):
        self.p.build()
        self.p.write("out/a.txt", "different\n")
        text = render(self.check(), 1, Ink(False))
        self.assertIn("no longer describe", text)
        self.assertIn("a build would fix these", text)

    def test_missing_and_unbuilt_are_counted_separately(self):
        self.p.write(
            "build.tenon",
            CHAIN + "\ntarget out/z.txt\n  run {python} tools/emit.py {out} z\n  needs src/s.txt\n",
        )
        self.p.build("out/a.txt")
        text = render(self.check(), 2, Ink(False))
        self.assertIn("unbuilt", text)


if __name__ == "__main__":
    unittest.main()
