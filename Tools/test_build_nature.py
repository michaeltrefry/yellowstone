#!/usr/bin/env python3
"""Unit tests for build_nature.own_roots / is_own and configure's draw distances:
python3 Tools/test_build_nature.py.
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
    import streaming  # noqa: E402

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


class FakeISM:
    """Stands in for an instanced static mesh component; records the properties set."""

    def __init__(self):
        self.props = {}

    def set_editor_property(self, name, value):
        self.props[name] = value

    def get_editor_property(self, name):
        return self.props.get(name, {"visible": True, "hidden_in_game": False}.get(name, 0))

    def set_collision_profile_name(self, name):
        pass

    def set_material(self, slot, mat):
        pass

    def set_cull_distance(self, cm):
        self.props["cull_distance"] = cm


class DrawDistances(unittest.TestCase):
    """Billboards start drawing where the near trees stop (WILD-21). The near limit of an
    instanced mesh is its min draw distance; its start cull distance is where instances
    begin to fade out, so it must not carry the near limit."""

    def configure(self, what, kind="lodgepole_pine", has_far=True):
        return self.component(what, kind, has_far).props

    def component(self, what, kind="lodgepole_pine", has_far=True):
        comp = FakeISM()
        info = mock.Mock(materials=[])
        with mock.patch.object(bn.unreal, "InstancedStaticMeshComponent", FakeISM):
            bn.configure(comp, what, bn.KIND_SETTINGS[kind], info, has_far)
        return comp

    def test_billboards_draw_only_past_the_near_trees(self):
        props = self.configure("far")
        self.assertEqual(props["instance_min_draw_distance"], int(bn.NEAR_END_M * 100))
        self.assertEqual(props["instance_end_cull_distance"], int(bn.FAR_END_M * 100))
        self.assertNotIn("instance_start_cull_distance", props)

    def test_near_trees_draw_from_the_camera_to_the_switch(self):
        props = self.configure("near")
        self.assertEqual(props["instance_min_draw_distance"], 0)
        self.assertEqual(props["instance_end_cull_distance"], int(bn.NEAR_END_M * 100))
        self.assertNotIn("instance_start_cull_distance", props)

    def test_rocks_and_saplings_draw_from_the_camera(self):
        for what, kind, end_m in (("near", "boulders", bn.KIND_SETTINGS["boulders"]["cull_m"]),
                                  ("sapling", "lodgepole_pine", bn.SAPLING_END_M)):
            with self.subTest(kind=kind, what=what):
                props = self.configure(what, kind, has_far=kind == "lodgepole_pine")
                self.assertEqual(props["instance_min_draw_distance"], 0)
                self.assertEqual(props["instance_end_cull_distance"], int(end_m * 100))


    def test_hlods_merge_the_billboards(self):
        """streaming.hlod_use picks the billboards by their near limit: the cells' HLODs are
        merged from them, so the far forest must not vanish when the limit moves."""
        cases = (("far", "lodgepole_pine", True, "merge"), ("near", "lodgepole_pine", True, None),
                 ("sapling", "lodgepole_pine", True, None), ("near", "aspen", False, "instance"),
                 ("near", "boulders", False, None), ("collider", "lodgepole_pine", True, None))
        for what, kind, has_far, use in cases:
            with self.subTest(what=what, kind=kind):
                comp = self.component(what, kind, has_far)
                with mock.patch.object(streaming.unreal, "InstancedStaticMeshComponent", FakeISM):
                    self.assertEqual(streaming.hlod_use(comp), use)


if __name__ == "__main__":
    unittest.main()
