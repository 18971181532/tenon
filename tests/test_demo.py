"""The demo is a claim about the engine, so it gets tested like one."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest

from tenon.cli import main
from tenon.demo import make, run_demo
from tenon.ink import Ink


class Demo(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="tenon-demo-test-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.directory, ignore_errors=True))

    def demo(self, keep: str | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = run_demo(keep=keep, ink=Ink(False))
        return code, out.getvalue()

    def test_it_finishes_happily(self):
        code, _ = self.demo()
        self.assertEqual(code, 0)

    def test_it_shows_the_five_steps(self):
        _, text = self.demo()
        for step in ("1. build everything", "2. build again", "3. touch", "4. edit", "5. overwrite"):
            self.assertIn(step, text)

    def test_the_numbers_it_reports_are_the_numbers_it_gets(self):
        _, text = self.demo()
        self.assertIn("5 built, 0 up to date", text)   # everything, once
        self.assertIn("0 built, 5 up to date", text)   # and not again ...
        self.assertIn("2 built, 3 up to date", text)   # one page and the index
        self.assertIn("1 built, 4 up to date", text)   # the scribbled page only

    def test_a_kept_project_is_finished_and_up_to_date(self):
        code, _ = self.demo(keep=self.directory)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(os.path.join(self.directory, "build.tenon")))

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["-C", self.directory, "--color", "never", "build"])
        self.assertEqual(code, 0)
        self.assertIn("0 built", out.getvalue())

    def test_a_kept_project_survives_its_outputs_being_deleted(self):
        self.demo(keep=self.directory)
        os.remove(os.path.join(self.directory, "build", "a.html"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["-C", self.directory, "--color", "never", "build"])
        self.assertIn("1 built", out.getvalue())


class Making(unittest.TestCase):
    def test_make_writes_the_whole_project(self):
        directory = tempfile.mkdtemp(prefix="tenon-make-")
        self.addCleanup(lambda: __import__("shutil").rmtree(directory, ignore_errors=True))
        make(directory)
        for name in ("build.tenon", "tools/md2html.py", "content/a.md", "styles/base.css"):
            self.assertTrue(os.path.exists(os.path.join(directory, name)), name)


if __name__ == "__main__":
    unittest.main()
