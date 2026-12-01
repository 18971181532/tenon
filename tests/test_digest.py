"""Hashing, and the one property the whole engine leans on."""

from __future__ import annotations

import os
import tempfile
import unittest

from tenon import digest


class Files(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="tenon-digest-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.directory, ignore_errors=True))

    def write(self, name: str, data: bytes) -> str:
        path = os.path.join(self.directory, name)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def test_the_same_bytes_give_the_same_digest(self):
        first = self.write("a", b"hello")
        second = self.write("b", b"hello")
        self.assertEqual(digest.of_file(first), digest.of_file(second))

    def test_different_bytes_give_a_different_digest(self):
        self.assertNotEqual(digest.of_bytes(b"a"), digest.of_bytes(b"b"))

    def test_an_empty_file_still_has_a_digest(self):
        path = self.write("empty", b"")
        self.assertNotEqual(digest.of_file(path), digest.ABSENT)

    def test_a_missing_file_is_told_apart_from_an_empty_one(self):
        self.assertEqual(digest.of_file(os.path.join(self.directory, "gone")), digest.ABSENT)

    def test_a_large_file_is_read_to_the_end(self):
        blob = b"x" * (3 * digest.CHUNK + 17)
        path = self.write("big", blob)
        self.assertEqual(digest.of_file(path), digest.of_bytes(blob))


class Fields(unittest.TestCase):
    """Without length prefixes, ("ab","c") and ("a","bc") would collide."""

    def build(self, *fields: str) -> str:
        builder = digest.Builder("test")
        for index, value in enumerate(fields):
            builder.field(str(index), value)
        return builder.digest()

    def test_splitting_a_value_differently_changes_the_digest(self):
        self.assertNotEqual(self.build("ab", "c"), self.build("a", "bc"))

    def test_the_same_fields_in_the_same_order_agree(self):
        self.assertEqual(self.build("a", "b"), self.build("a", "b"))

    def test_the_order_of_fields_matters(self):
        self.assertNotEqual(self.build("a", "b"), self.build("b", "a"))

    def test_a_mapping_is_sorted_so_insertion_order_does_not_matter(self):
        first = digest.Builder("t").mapping("m", {"a": "1", "b": "2"}).digest()
        second = digest.Builder("t").mapping("m", {"b": "2", "a": "1"}).digest()
        self.assertEqual(first, second)

    def test_a_mapping_is_not_the_same_as_a_sequence_of_names(self):
        mapped = digest.Builder("t").mapping("m", {"a": "1"}).digest()
        listed = digest.Builder("t").sequence("m", ["a", "1"]).digest()
        self.assertNotEqual(mapped, listed)

    def test_short_is_the_first_few_digits(self):
        self.assertEqual(digest.short("0123456789abcdef", 4), "0123")

    def test_short_leaves_absent_alone(self):
        self.assertEqual(digest.short(digest.ABSENT), digest.ABSENT)


if __name__ == "__main__":
    unittest.main()
