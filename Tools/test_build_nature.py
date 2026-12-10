#!/usr/bin/env python3
"""Unit tests for build_nature.own_roots / is_own: python3 Tools/test_build_nature.py.
build_nature runs in the editor; a stand-in `unreal` module lets it import here."""
import os
import sys
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
_unreal = mock.MagicMock()
_unreal.Paths.convert_relative_path_to_full.return_value = os.path.dirname(TOOLS)
with mock.patch.dict(sys.modules, {"unreal": _unreal}):
    import build_nature as bn  # noqa: E402

TEST_MAP = "/Game/Test/WaterPluginTest"


class OwnPackages(unittest.TestCase):
    def test_main_map_saves_only_own_folders(self):
        self.assertTrue(bn.is_own("/Game/Maps/Tetons", "/Game/Maps/Tetons"))
        self.assertTrue(bn.is_own("/Game/__ExternalActors__/Maps/Tetons/0/AB/X", "/Game/Maps/Tetons"))
        self.assertTrue(bn.is_own("/Game/Terrain/MI_TetonTerrain", "/Game/Maps/Tetons"))
        self.assertFalse(bn.is_own(TEST_MAP, "/Game/Maps/Tetons"))
        self.assertFalse(bn.is_own("/Game/Fab/Megascans/X/M_X", "/Game/Maps/Tetons"))

    def test_test_map_and_its_packages(self):
        for name in (TEST_MAP, f"{TEST_MAP}_HLODLayer_Merged",
                     "/Game/__ExternalActors__/Test/WaterPluginTest/6/MH/ABC",
                     "/Game/__ExternalObjects__/Test/WaterPluginTest/6/MH/ABC"):
            with self.subTest(name=name):
                self.assertTrue(bn.is_own(name, TEST_MAP))

    def test_not_sibling_maps_or_packs(self):
        for name in (f"{TEST_MAP}2", "/Game/Test/WaterPluginTest2_HLODLayer_Merged",
                     "/Game/__ExternalActors__/Test/WaterPluginTest2/6/MH/ABC",
                     "/Game/Test/Lakes/SM_Jenny", "/Game/Fab/Megascans/X/M_X",
                     "/Game/GraniteFormations/Textures/T_X"):
            with self.subTest(name=name):
                self.assertFalse(bn.is_own(name, TEST_MAP))

    def test_prefixes_end_in_a_separator(self):
        for root in bn.own_roots(TEST_MAP):
            self.assertTrue(root.endswith(("/", "_")), root)


if __name__ == "__main__":
    unittest.main()
