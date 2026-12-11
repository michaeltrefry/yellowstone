#!/usr/bin/env python3
"""Unit tests for build_nature.own_roots / is_own, configure's draw distances and gather's
billboard groups:
python3 Tools/test_build_nature.py.
build_nature runs in the editor; a stand-in `unreal` module lets it import here."""
import os
import sys
import types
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
        self.materials = {}
        self.profile = None

    def set_editor_property(self, name, value):
        self.props[name] = value

    def get_editor_property(self, name):
        return self.props.get(name, {"visible": True, "hidden_in_game": False}.get(name, 0))

    def set_collision_profile_name(self, name):
        self.profile = name

    def set_material(self, slot, mat):
        self.materials[slot] = mat

    def set_cull_distance(self, cm):
        self.props["cull_distance"] = cm


TOP_SLOT = 2
HIDDEN = object()


class DrawDistances(unittest.TestCase):
    """Billboards start drawing at BILLBOARD_START_M, inside the near trees' NEAR_END_M, and
    without their top card out to TOP_CARD_M (WILD-21). The near limit of an instanced mesh is its min draw distance; its
    start cull distance is where instances begin to fade out, so it must not carry the
    near limit."""

    def configure(self, what, kind="lodgepole_pine", has_far=True, top_slot=TOP_SLOT):
        return self.component(what, kind, has_far, top_slot).props

    def component(self, what, kind="lodgepole_pine", has_far=True, top_slot=TOP_SLOT):
        comp = FakeISM()
        info = mock.Mock(materials=[], top_slot=top_slot if what in ("band", "cards", "far", "mid") else None)
        with mock.patch.object(bn.unreal, "InstancedStaticMeshComponent", FakeISM), \
                mock.patch.object(bn, "hidden_material", return_value=HIDDEN):
            bn.configure(comp, what, bn.KIND_SETTINGS[kind], info, has_far)
        return comp

    def test_distances_follow_each_other(self):
        self.assertLessEqual(bn.BILLBOARD_START_M, bn.NEAR_END_M)
        self.assertLess(bn.NEAR_END_M, bn.TOP_CARD_M)
        self.assertLess(bn.TOP_CARD_M, bn.FAR_END_M)
        self.assertLess(bn.BILLBOARD_START_M, bn.IMPOSTOR_START_M)
        self.assertLessEqual(bn.IMPOSTOR_START_M, bn.NEAR_END_M)

    def test_impostors_draw_from_their_start_to_the_far_end_and_always_turn(self):
        comp = self.component("impostor")
        self.assertEqual(comp.props["instance_min_draw_distance"], int(bn.IMPOSTOR_START_M * 100))
        self.assertEqual(comp.props["instance_end_cull_distance"], int(bn.FAR_END_M * 100))
        # The material turns the quads towards the viewer: no world position offset cut-off.
        self.assertNotIn("world_position_offset_disable_distance", comp.props)
        self.assertIs(comp.props["cast_shadow"], True)
        self.assertIs(comp.props["visible_in_ray_tracing"], False)
        self.assertIs(comp.props["affect_distance_field_lighting"], False)

    def test_cards_hide_their_top_card_and_stop_where_impostors_start(self):
        comp = self.component("cards")
        self.assertEqual(comp.props["instance_min_draw_distance"], int(bn.BILLBOARD_START_M * 100))
        self.assertEqual(comp.props["instance_end_cull_distance"], int(bn.IMPOSTOR_START_M * 100))
        self.assertIs(comp.materials[TOP_SLOT], HIDDEN)

    def test_band_billboards_draw_from_the_switch_without_their_top_card(self):
        comp = self.component("band")
        self.assertEqual(comp.props["instance_min_draw_distance"], int(bn.BILLBOARD_START_M * 100))
        self.assertEqual(comp.props["instance_end_cull_distance"], int(bn.TOP_CARD_M * 100))
        self.assertIs(comp.materials[TOP_SLOT], HIDDEN)
        self.assertNotIn("instance_start_cull_distance", comp.props)

    def test_far_billboards_keep_their_top_card_past_the_band(self):
        comp = self.component("far")
        self.assertEqual(comp.props["instance_min_draw_distance"], int(bn.TOP_CARD_M * 100))
        self.assertEqual(comp.props["instance_end_cull_distance"], int(bn.FAR_END_M * 100))
        self.assertNotIn(TOP_SLOT, comp.materials)
        self.assertNotIn("instance_start_cull_distance", comp.props)

    def test_band_leaves_ray_tracing_and_distance_fields_to_the_far_component(self):
        band, far = self.component("band"), self.component("far")
        self.assertIs(band.props["visible_in_ray_tracing"], False)
        self.assertIs(band.props["affect_distance_field_lighting"], False)
        self.assertNotIn("visible_in_ray_tracing", far.props)
        self.assertNotIn("affect_distance_field_lighting", far.props)

    def test_collision_and_shadows(self):
        """Visual meshes never collide (the hidden colliders do); every pine component casts
        shadows, the band too (the far component casts none nearer than TOP_CARD_M)."""
        for what, profile, shadow in (("near", "NoCollision", True), ("band", "NoCollision", True),
                                      ("far", "NoCollision", True), ("collider", "BlockAll", False)):
            with self.subTest(what=what):
                comp = self.component(what)
                self.assertEqual(comp.profile, profile)
                self.assertIs(comp.props["cast_shadow"], shadow)

    def test_check_nature_tells_the_band_from_the_far_billboards(self):
        self.assertTrue(bn.is_band(self.component("band")))
        self.assertTrue(bn.is_band(self.component("cards")))
        for what in ("far", "near", "sapling", "impostor"):
            with self.subTest(what=what):
                self.assertFalse(bn.is_band(self.component(what)))

    def test_top_card_slot_matches_any_case(self):
        self.assertEqual(bn.top_card_slot(["Right_baked", "Front_baked", "Top_baked"]), 2)
        self.assertEqual(bn.top_card_slot(["right_baked", "TOP_BAKED"]), 1)
        self.assertIsNone(bn.top_card_slot(["Right_baked", "Front_baked"]))

    def test_billboards_without_a_top_card_start_at_the_billboard_start(self):
        props = self.configure("far", top_slot=None)
        self.assertEqual(props["instance_min_draw_distance"], int(bn.BILLBOARD_START_M * 100))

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
        """streaming.hlod_use picks the far billboards: the cells' HLODs are merged from them,
        so the far forest must not vanish when the limits move, and the band billboards
        (which stop long before the HLODs start) must not be merged twice. The impostors are
        merged too: as instances they cost 1-6 ms more frame time (WILD-23 review)."""
        cases = (("far", "lodgepole_pine", True, "merge"), ("band", "lodgepole_pine", True, None),
                 ("impostor", "lodgepole_pine", True, "merge"), ("cards", "lodgepole_pine", True, None),
                 ("near", "lodgepole_pine", True, None),
                 ("sapling", "lodgepole_pine", True, None), ("near", "aspen", False, "instance"),
                 ("near", "boulders", False, None), ("collider", "lodgepole_pine", True, None))
        for what, kind, has_far, use in cases:
            with self.subTest(what=what, kind=kind):
                comp = self.component(what, kind, has_far)
                with mock.patch.object(streaming.unreal, "InstancedStaticMeshComponent", FakeISM):
                    self.assertEqual(streaming.hlod_use(comp), use)


class GatherBillboards(unittest.TestCase):
    """gather() puts each full-size pine's billboard in a far group, and in a band group too
    when the billboard has a top card to hide."""

    def gathered(self, top_slot, impostor=False, scale=1.0, far_height=1500.0):
        near = types.SimpleNamespace(path="/near", height=1500.0)
        far = types.SimpleNamespace(path="/far", height=far_height, top_slot=top_slot)
        imps = {"/near": types.SimpleNamespace(path="/imp")} if impostor else {}
        meshes = types.SimpleNamespace(kinds={"lodgepole_pine": ([near], [], [far])}, impostors=imps,
                                       table={"lodgepole_pine": {"collision": False}}, collider=None)
        # x, y, quaternion, scale, sink, variant, role (0: full size)
        placement = {"lodgepole_pine": [1000.0, 2000.0, 0.0, 0.0, 0.0, 1.0, scale, 0.0, 0.5, 0.0]}
        with mock.patch.object(bn, "transform", side_effect=lambda loc, q, s3: s3):
            cells, counts, _ = bn.gather(placement, meshes, None)
        self.assertEqual(counts, {"lodgepole_pine": 1})
        (groups,) = cells.values()
        return groups

    def groups(self, top_slot, impostor=False):
        return {key: len(v) for key, v in self.gathered(top_slot, impostor).items()}

    def test_billboard_with_a_top_card_gets_a_band(self):
        self.assertEqual(self.groups(2), {("near", "/near"): 1, ("band", "/far"): 1, ("far", "/far"): 1})

    def test_billboard_without_a_top_card_gets_no_band(self):
        self.assertEqual(self.groups(None), {("near", "/near"): 1, ("far", "/far"): 1})

    def test_an_impostor_replaces_the_far_billboard(self):
        self.assertEqual(self.groups(2, impostor=True),
                         {("near", "/near"): 1, ("cards", "/far"): 1, ("impostor", "/imp"): 1})

    def test_the_impostor_takes_the_near_meshs_scale_not_the_billboards(self):
        """The impostor is a picture of the near mesh, so it has the near tree's scale s; the
        billboard is fitted to the near tree's height (fs = s x near height / far height)."""
        groups = self.gathered(2, impostor=True, scale=1.2, far_height=1000.0)
        self.assertEqual(groups[("near", "/near")], [(1.2, 1.2, 1.2)])
        self.assertEqual(groups[("impostor", "/imp")], [(1.2, 1.2, 1.2)])
        (fs,) = {v for t in groups[("cards", "/far")] for v in t}
        self.assertAlmostEqual(fs, 1.8)


class GatherPastTheEdge(unittest.TestCase):
    """gather(band=True) (WILD-24): each record's own ground height, and only the groups that
    can be seen from inside the map."""

    def gathered(self, d_m, impostor=True, collision=True, top_slot=2):
        near = types.SimpleNamespace(path="/near", height=1500.0)
        far = types.SimpleNamespace(path="/far", height=1500.0, top_slot=top_slot)
        imps = {"/near": types.SimpleNamespace(path="/imp")} if impostor else {}
        meshes = types.SimpleNamespace(kinds={"lodgepole_pine": ([near], [], [far])}, impostors=imps,
                                       table={"lodgepole_pine": {"collision": collision}}, collider=None)
        x = bn.EDGE_HALF_CM + d_m * 100.0
        # x, y, quaternion, scale, sink, variant, role (0: full size), ground z (cm)
        placement = {"lodgepole_pine": [x, 2000.0, 0.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.5, 0.0, 12345.0]}
        with mock.patch.object(bn, "transform", side_effect=lambda loc, q, s3: loc), \
                mock.patch.object(bn, "collider", side_effect=AssertionError("no colliders past the edge")):
            cells, counts, ground_at = bn.gather(placement, meshes, None, band=True)
        self.assertEqual(counts, {"lodgepole_pine": 1})
        self.assertEqual(ground_at, {})
        return cells

    def test_near_the_edge_the_tree_draws_close_up_on_its_own_ground(self):
        (groups,) = self.gathered(10.0).values()
        self.assertEqual(set(groups), {("near", "/near"), ("cards", "/far"), ("impostor", "/imp")})
        self.assertEqual(groups[("near", "/near")][0][2], 12345.0)

    def test_further_out_only_what_draws_from_afar(self):
        (groups,) = self.gathered(500.0).values()
        self.assertEqual(set(groups), {("impostor", "/imp")})
        (groups,) = self.gathered(100.0, impostor=False).values()
        self.assertEqual(set(groups), {("band", "/far"), ("far", "/far")})

    def test_cells_continue_the_map_grid(self):
        (cell,) = self.gathered(500.0)
        self.assertEqual(cell[1], 16)   # the first column past the east edge of a 16-cell map

    def test_band_sees(self):
        settings = bn.KIND_SETTINGS["lodgepole_pine"]
        self.assertFalse(bn.band_sees("collider", settings, 0.0))
        self.assertTrue(bn.band_sees("near", settings, bn.NEAR_END_M - 1))
        self.assertFalse(bn.band_sees("near", settings, bn.NEAR_END_M + 1))
        self.assertTrue(bn.band_sees("near", settings, 5000.0, has_far=False))
        self.assertFalse(bn.band_sees("sapling", settings, bn.SAPLING_END_M + 1))
        self.assertTrue(bn.band_sees("near", bn.KIND_SETTINGS["boulders"], 250.0))


class FindImpostors(unittest.TestCase):
    """find_impostors uses an impostor only when bake_impostors says it can be drawn."""

    def test_only_usable_impostors_are_used_and_partial_ones_are_named(self):
        problems = {"/a/SM_A": None, "/b/SM_B": bn.bake_impostors.MISSING,
                    "/c/SM_C": "its quad's material slot 0 is /Game/Nature/M_PineImpostor, not /x/MI_C"}
        warnings = []
        found = bn.find_impostors(list(problems), problems.get, lambda p: {"mesh": p + "_Impostor"},
                                  warnings.append)
        self.assertEqual(found, {"/a/SM_A": "/a/SM_A_Impostor"})
        self.assertEqual(len(warnings), 1)
        self.assertIn("/c/SM_C", warnings[0])
        self.assertIn("billboards", warnings[0])


if __name__ == "__main__":
    unittest.main()
