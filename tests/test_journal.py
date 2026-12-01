"""The journal: a claim about the past, and what happens when it is stale."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from tenon.errors import JournalError
from tenon.journal import FORMAT, Entry, Journal


def entry(target: str = "a", fingerprint: str = "f" * 64) -> Entry:
    return Entry(
        target=target,
        fingerprint=fingerprint,
        inputs={"src/s.txt": "1" * 64},
        outputs={target: "2" * 64},
        discovered=("src/d.txt",),
        command="python build.py",
        env={"MODE": "fast"},
    )


class RoundTrip(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="tenon-journal-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.directory, ignore_errors=True))

    def test_a_record_survives_a_reload(self):
        journal = Journal(self.directory)
        journal.record(entry())
        journal.save()

        again = Journal.load(self.directory)
        self.assertIn("a", again)
        restored = again.get("a")
        self.assertEqual(restored.fingerprint, "f" * 64)
        self.assertEqual(restored.inputs, {"src/s.txt": "1" * 64})
        self.assertEqual(restored.discovered, ("src/d.txt",))
        self.assertEqual(restored.command, "python build.py")
        self.assertEqual(restored.env, {"MODE": "fast"})

    def test_the_log_alone_is_enough(self):
        # A build that is killed never reaches save(); the log has to carry it.
        journal = Journal(self.directory)
        journal.record(entry())
        self.assertFalse(os.path.exists(journal.snapshot))
        self.assertEqual(len(Journal.load(self.directory)), 1)

    def test_the_log_wins_over_an_older_snapshot(self):
        journal = Journal(self.directory)
        journal.record(entry(fingerprint="a" * 64))
        journal.save()
        journal.record(entry(fingerprint="b" * 64))
        self.assertEqual(Journal.load(self.directory).get("a").fingerprint, "b" * 64)

    def test_saving_folds_the_log_away(self):
        journal = Journal(self.directory)
        journal.record(entry())
        journal.save()
        self.assertFalse(os.path.exists(journal.log))
        self.assertTrue(os.path.exists(journal.snapshot))

    def test_the_snapshot_is_sorted_so_it_can_be_diffed(self):
        journal = Journal(self.directory)
        for name in ("z", "a", "m"):
            journal.record(entry(name))
        journal.save()
        with open(journal.snapshot, encoding="utf-8") as handle:
            text = handle.read()
        self.assertLess(text.index('"a"'), text.index('"m"'))
        self.assertLess(text.index('"m"'), text.index('"z"'))
        self.assertTrue(text.endswith("\n"))

    def test_forgetting_a_target_removes_it_even_after_a_reload(self):
        journal = Journal(self.directory)
        journal.record(entry())
        journal.forget("a")
        self.assertEqual(len(journal), 0)
        self.assertEqual(len(Journal.load(self.directory)), 0)

    def test_wiping_leaves_nothing_behind(self):
        journal = Journal(self.directory)
        journal.record(entry())
        journal.save()
        journal.wipe()
        self.assertEqual(len(Journal.load(self.directory)), 0)
        self.assertEqual(os.listdir(self.directory), [])


class Refusals(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="tenon-journal-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.directory, ignore_errors=True))

    def write(self, name: str, text: str) -> None:
        with open(os.path.join(self.directory, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_a_journal_from_the_future_is_refused(self):
        self.write("journal", json.dumps({"j": FORMAT + 1}) + "\n")
        with self.assertRaises(JournalError) as caught:
            Journal.load(self.directory)
        self.assertIn("this tenon speaks", caught.exception.message)

    def test_a_line_that_is_not_json_is_refused_with_its_line_number(self):
        self.write("journal", json.dumps({"j": FORMAT}) + "\nnot json\n")
        with self.assertRaises(JournalError) as caught:
            Journal.load(self.directory)
        self.assertIn(":2:", caught.exception.message)

    def test_an_entry_missing_its_target_is_refused(self):
        self.write("journal", json.dumps({"j": FORMAT}) + "\n" + json.dumps({"fp": "x"}) + "\n")
        with self.assertRaises(JournalError):
            Journal.load(self.directory)

    def test_the_error_says_the_journal_is_only_a_cache(self):
        self.write("journal", "{{{\n")
        with self.assertRaises(JournalError) as caught:
            Journal.load(self.directory)
        self.assertIn("delete .tenon/", caught.exception.hint)


if __name__ == "__main__":
    unittest.main()
