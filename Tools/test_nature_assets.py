#!/usr/bin/env python3
"""Unit tests for nature_assets.py and the committed table: python3 Tools/test_nature_assets.py"""
import copy
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_fab  # noqa: E402
import nature_assets  # noqa: E402

KIND = {"collision": False, "near": ["/Game/A/SM_A"], "far": []}


def table(**overrides):
    kinds = {k: copy.deepcopy(KIND) for k in nature_assets.REQUIRED_KINDS}
    kinds.update(overrides)
    return {"kinds": kinds}


class Table(unittest.TestCase):
    def test_committed_table_is_valid(self):
        kinds = nature_assets.load()
        self.assertTrue(set(nature_assets.REQUIRED_KINDS) <= set(kinds))

    def test_committed_paths_are_outside_own_content(self):
        # Fab models live in pack folders, never in the project's own (committed) folders.
        for name, kind in nature_assets.load().items():
            for p in kind["near"] + kind["far"]:
                top = p.split("/")[2].lower()
                self.assertNotIn(top, check_fab.OWN_CONTENT_DIRS, f"{name}: {p}")

    def test_good_table_has_no_problems(self):
        self.assertEqual(nature_assets.check(table()), [])

    def test_bad_shapes_are_named(self):
        cases = {
            "missing kind": ({"kinds": {}}, "kind 'grass' is missing"),
            "collision": (table(grass={"near": [], "far": []}), "grass: 'collision'"),
            "object path": (table(grass=dict(KIND, near=["/Game/A/SM_A.SM_A"])), "not a package path"),
            "not /Game": (table(grass=dict(KIND, near=["Game/A"])), "not a package path"),
            "duplicate": (table(grass=dict(KIND, near=["/Game/A", "/Game/A"])), "twice"),
            "far only": (table(grass=dict(KIND, near=[], far=["/Game/A"])), "no 'near'"),
            "unknown field": (table(grass=dict(KIND, mesh="/Game/A")), "unknown fields"),
        }
        for label, (t, expected) in cases.items():
            with self.subTest(label):
                self.assertTrue(any(expected in p for p in nature_assets.check(t)),
                                nature_assets.check(t))


class Report(unittest.TestCase):
    def test_names_missing_kinds(self):
        kinds = {
            "grass": {"collision": False, "near": ["/Game/G/A", "/Game/G/B"], "far": []},
            "aspen": {"collision": True, "near": ["/Game/T/A"], "far": ["/Game/T/F"]},
            "sagebrush": {"collision": False, "near": [], "far": []},
        }
        lines = []
        missing = nature_assets.report(kinds, lambda p: p == "/Game/G/A", lines.append)
        self.assertEqual(missing, ["aspen", "sagebrush"])
        self.assertIn("Wilderness nature: missing kinds: aspen, sagebrush", lines)
        self.assertIn("Wilderness nature: grass asset not found: /Game/G/B", lines)
        self.assertIn("Wilderness nature: sagebrush missing (not in the table yet)", lines)

    def test_nothing_missing(self):
        lines = []
        self.assertEqual(nature_assets.report({"grass": KIND}, lambda p: True, lines.append), [])
        self.assertEqual(lines[-1], "Wilderness nature: missing kinds: none")


class GitIgnore(unittest.TestCase):
    def test_allowlist_matches_own_content_dirs(self):
        # .gitignore ignores every top-level Content folder except the project's own.
        with open(os.path.join(HERE, "..", ".gitignore"), encoding="utf-8") as f:
            allowed = {m.lower() for m in re.findall(r"^!/Content/([^/]+)/$", f.read(), re.M)}
        self.assertEqual(allowed, check_fab.OWN_CONTENT_DIRS - {"test"})


if __name__ == "__main__":
    unittest.main()
