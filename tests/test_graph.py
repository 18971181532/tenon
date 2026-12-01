"""Turning statements into a graph, including the two ways that can fail."""

from __future__ import annotations

import unittest

from tenon.buildfile import parse
from tenon.errors import GraphError
from tenon.graph import build
from tests.support import Project


class Shape(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.clean_up)
        self.project.write("src/s.txt", "s\n")

    def graph(self, text: str):
        return build(parse(text), self.project.root)

    def test_a_need_that_has_a_rule_is_an_edge(self):
        graph = self.graph(
            "target a\n  run x\ntarget b\n  run y\n  needs a\n"
        )
        self.assertEqual(graph.edges["b"], ("a",))
        self.assertEqual(graph.sources["b"], ())

    def test_a_need_that_exists_is_a_source(self):
        graph = self.graph("target a\n  run x\n  needs src/s.txt\n")
        self.assertEqual(graph.edges["a"], ())
        self.assertEqual(graph.sources["a"], ("src/s.txt",))

    def test_a_target_and_a_source_can_sit_side_by_side(self):
        graph = self.graph(
            "target a\n  run x\n  needs src/s.txt\ntarget b\n  run y\n  needs a src/s.txt\n"
        )
        self.assertEqual(graph.edges["b"], ("a",))
        self.assertEqual(graph.sources["b"], ("src/s.txt",))

    def test_targets_keep_the_order_the_file_gave_them(self):
        graph = self.graph("target z\n  run x\ntarget a\n  run y\n")
        self.assertEqual(graph.targets, ("z", "a"))

    def test_roots_are_the_ones_nobody_needs(self):
        graph = self.graph(
            "target a\n  run x\ntarget b\n  run y\n  needs a\ntarget c\n  run z\n"
        )
        self.assertEqual(graph.roots(), ("b", "c"))

    def test_the_reverse_edges_say_who_cares(self):
        graph = self.graph(
            "target a\n  run x\ntarget b\n  run y\n  needs a\ntarget c\n  run z\n  needs a\n"
        )
        self.assertEqual(graph.dependents()["a"], ("b", "c"))


class Order(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.clean_up)

    def graph(self, text: str):
        return build(parse(text), self.project.root)

    def test_a_target_comes_after_what_it_needs(self):
        graph = self.graph(
            "target top\n  run x\n  needs mid\ntarget mid\n  run y\n  needs low\ntarget low\n  run z\n"
        )
        self.assertEqual(graph.order(("top",)), ["low", "mid", "top"])

    def test_the_order_is_stable_against_the_file(self):
        text = (
            "target a\n  run x\n"
            "target b\n  run y\n"
            "target c\n  run z\n  needs a b\n"
        )
        graph = self.graph(text)
        self.assertEqual(graph.order(("c",)), ["a", "b", "c"])
        self.assertEqual(graph.order(("c",)), graph.order(("c",)))

    def test_order_only_walks_what_was_asked_for(self):
        graph = self.graph("target a\n  run x\ntarget b\n  run y\n  needs a\ntarget c\n  run z\n")
        self.assertEqual(graph.order(("a",)), ["a"])

    def test_a_phony_name_expands_inside_order(self):
        graph = self.graph(
            "target a\n  run x\ntarget b\n  run y\nphony both: a b\n"
        )
        self.assertEqual(sorted(graph.order(("both",))), ["a", "b"])

    def test_closure_is_the_targets_needed_to_make_them(self):
        graph = self.graph(
            "target a\n  run x\ntarget b\n  run y\n  needs a\ntarget c\n  run z\n"
        )
        self.assertEqual(graph.closure(("b",)), {"a", "b"})


class Refusals(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.clean_up)

    def graph(self, text: str):
        return build(parse(text), self.project.root)

    def test_a_need_nothing_builds_is_an_error_that_names_the_line(self):
        with self.assertRaises(GraphError) as caught:
            self.graph("target a\n  run x\n  needs nope.txt\n")
        self.assertIn("nothing builds", caught.exception.message)
        self.assertIn("nope.txt", caught.exception.message)
        self.assertIn("line 1", caught.exception.notes[0])

    def test_a_directory_in_needs_is_refused_rather_than_never_matching(self):
        import os

        os.makedirs(os.path.join(self.project.root, "data"), exist_ok=True)
        with self.assertRaises(GraphError) as caught:
            self.graph("target a\n  run x\n  needs data\n")
        self.assertIn("which is a directory", caught.exception.message)

    def test_a_loop_is_reported_as_the_path_that_closes_it(self):
        with self.assertRaises(GraphError) as caught:
            self.graph("target a\n  run x\n  needs b\ntarget b\n  run y\n  needs a\n")
        self.assertIn("a -> b -> a", caught.exception.message)

    def test_a_target_that_needs_itself_is_a_loop(self):
        with self.assertRaises(GraphError) as caught:
            self.graph("target a\n  run x\n  needs a\n")
        self.assertIn("a -> a", caught.exception.message)

    def test_a_loop_further_in_is_found_too(self):
        with self.assertRaises(GraphError) as caught:
            self.graph(
                "target top\n  run x\n  needs a\n"
                "target a\n  run y\n  needs b\n"
                "target b\n  run z\n  needs c\n"
                "target c\n  run w\n  needs a\n"
            )
        self.assertIn("a -> b -> c -> a", caught.exception.message)


if __name__ == "__main__":
    unittest.main()
