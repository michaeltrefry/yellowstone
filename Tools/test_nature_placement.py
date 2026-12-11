#!/usr/bin/env python3
"""Unit tests for nature_placement.py: python3 Tools/test_nature_placement.py (needs numpy, Pillow)."""
import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nature_placement as npl  # noqa: E402

IDS = {"nodata": 0, "lodgepole_pine": 1, "spruce_fir": 2, "aspen": 3, "sagebrush": 4, "meadow": 5,
       "willow_wetland": 6, "bare_rock": 7, "snow": 8, "water": 9}
CELL_CM = 1000.0
N = 120  # 1.2 km square test map


def synthetic():
    """Four quarters: lodgepole (NW), sagebrush (NE), a steep bare-rock slope (SW) and
    water (SE), with a square lake inside the lodgepole quarter."""
    cls = np.full((N, N), IDS["sagebrush"], np.uint8)
    h = N // 2
    cls[:h, :h] = IDS["lodgepole_pine"]
    cls[h:, :h] = IDS["bare_rock"]
    cls[h:, h:] = IDS["water"]
    elev = np.full((N, N), 2100.0)
    # The rock quarter rises 1 m per metre westwards (45 degrees).
    cols = np.arange(N, dtype=np.float64)
    elev[h:, :h] = 2100.0 + (h - cols[:h]) * CELL_CM / 100.0
    lake = [(10000.0, 10000.0), (30000.0, 10000.0), (30000.0, 30000.0), (10000.0, 30000.0)]
    return npl.Inputs(cls, elev, [lake], IDS, CELL_CM, (0.0, 0.0))


class Geometry(unittest.TestCase):
    def test_point_in_polygon(self):
        square = np.array([(0, 0), (10, 0), (10, 10), (0, 10)], float)
        x = np.array([5, -1, 11, 5, 0.5, 9.9])
        y = np.array([5, 5, 5, 11, 0.5, 9.9])
        self.assertEqual(npl.point_in_polygon(x, y, square).tolist(), [True, False, False, False, True, True])

    def test_point_in_concave_polygon(self):
        # A U shape: the notch (5, 8) is outside.
        u = np.array([(0, 0), (10, 0), (10, 10), (7, 10), (7, 3), (3, 3), (3, 10), (0, 10)], float)
        self.assertEqual(npl.point_in_polygon([5, 5, 1], [8, 1, 8], u).tolist(), [False, True, True])

    def test_in_any_lake(self):
        lakes = [np.array([(0, 0), (10, 0), (10, 10), (0, 10)], float),
                 np.array([(20, 0), (30, 0), (30, 10), (20, 10)], float)]
        self.assertEqual(npl.in_any_lake([5, 15, 25], [5, 5, 5], lakes).tolist(), [True, False, True])

    def test_yaw_quat_matches_rotation_about_z(self):
        q = npl.yaw_quats(np.array([math.pi / 2]))
        v = npl.rotate(q, np.array([[1.0, 0.0, 0.0]]))
        np.testing.assert_allclose(v, [[0.0, 1.0, 0.0]], atol=1e-12)

    def test_tilt_takes_up_to_the_normal(self):
        rng = np.random.default_rng(1)
        n = rng.normal(size=(50, 3))
        n[:, 2] = np.abs(n[:, 2]) + 0.2
        n /= np.linalg.norm(n, axis=1, keepdims=True)
        n[0] = (0, 0, 1)  # flat ground: no tilt
        yaw = rng.uniform(0, 2 * math.pi, 50)
        q = npl.tilt_quats(n, yaw)
        np.testing.assert_allclose(np.linalg.norm(q, axis=1), 1.0, atol=1e-12)
        up = npl.rotate(q, np.tile([0.0, 0.0, 1.0], (50, 1)))
        np.testing.assert_allclose(up, n, atol=1e-9)


class Lookup(unittest.TestCase):
    def setUp(self):
        self.inputs = synthetic()

    def test_class_at(self):
        i = self.inputs
        self.assertEqual(i.class_at(np.array([100.0]), np.array([100.0]))[0], IDS["lodgepole_pine"])
        self.assertEqual(i.class_at(np.array([70000.0]), np.array([100.0]))[0], IDS["sagebrush"])
        self.assertEqual(i.class_at(np.array([100.0]), np.array([70000.0]))[0], IDS["bare_rock"])
        # Off the map: clipped to the edge cell, not an error.
        self.assertEqual(i.class_at(np.array([-5000.0]), np.array([-5000.0]))[0], IDS["lodgepole_pine"])

    def test_slope_and_normal(self):
        i = self.inputs
        self.assertAlmostEqual(i.slope_deg[90, 30], 45.0, places=6)
        self.assertAlmostEqual(i.slope_deg[10, 10], 0.0, places=6)
        # Ground rising westwards faces east: normal points +X.
        self.assertGreater(i.normal[90, 30, 0], 0.5)

    def test_jittered_grid_spacing(self):
        x, y = npl.jittered_grid(10.0, np.random.default_rng(0), self.inputs)
        self.assertEqual(len(x), (N * 10 // 10) ** 2)
        cells = set(zip((x // 1000).astype(int), (y // 1000).astype(int)))
        self.assertEqual(len(cells), len(x))  # one point per 10 m square

    def test_lake_margin_mask_covers_the_lake(self):
        mask = npl.lake_margin_mask(self.inputs, 4.0)
        inside = npl.mask_at(mask, self.inputs, np.array([20000.0, 10000.0 - 300]), np.array([20000.0, 20000.0]))
        outside = npl.mask_at(mask, self.inputs, np.array([10000.0 - 1000]), np.array([20000.0]))
        self.assertEqual(inside.tolist(), [True, True])
        self.assertEqual(outside.tolist(), [False])


class Placement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = synthetic()
        cls.result = npl.place(cls.inputs)

    def xy(self, kind):
        rec = self.result[kind]
        return rec[:, 0].astype(np.float64), rec[:, 1].astype(np.float64)

    def test_every_kind_has_records_of_the_right_shape(self):
        self.assertEqual(set(self.result), set(npl.KINDS))
        for kind, rec in self.result.items():
            self.assertEqual(rec.shape[1], len(npl.FIELDS), kind)

    def test_deterministic(self):
        again = npl.place(self.inputs)
        for kind in npl.KINDS:
            np.testing.assert_array_equal(self.result[kind], again[kind])

    def test_nothing_in_lakes_or_on_water(self):
        for kind in npl.KINDS:
            x, y = self.xy(kind)
            self.assertFalse(npl.in_any_lake(x, y, self.inputs.lakes).any(), kind)
            water = self.inputs.class_at(x, y) == IDS["water"]
            # Edge blur reads the class map up to EDGE_BLUR_M away, so allow points that close to land.
            deep = water & (x > 60000 + npl.EDGE_BLUR_M * 100) & (y > 60000 + npl.EDGE_BLUR_M * 100)
            self.assertFalse(deep.any(), kind)

    def test_trees_keep_off_the_shore(self):
        x, y = self.xy("lodgepole_pine")
        near = (x > 10000 - 300) & (x < 30000 + 300) & (y > 10000 - 300) & (y < 30000 + 300)
        self.assertFalse(near.any())

    def test_lodgepole_only_in_its_stands(self):
        x, y = self.xy("lodgepole_pine")
        self.assertGreater(len(x), 1000)
        blur = npl.EDGE_BLUR_M * 100
        self.assertTrue(((x < 60000 + blur) & (y < 60000 + blur)).all())
        density = len(x) / (0.36 - 0.04)  # per km^2 of the NW quarter less the lake
        self.assertGreater(density, 10000)  # at least 100 per hectare

    def test_rocks_on_bare_rock(self):
        x, y = self.xy("cliff_rock")
        self.assertGreater(len(x), 10)
        self.assertTrue((y > 60000 - npl.EDGE_BLUR_M * 100).all())
        # Cliff rocks lean with the 45 degree slope (at the quarter's edge the slope bends).
        q = self.result["cliff_rock"][:, 2:6].astype(np.float64)
        up = npl.rotate(q, np.tile([0.0, 0.0, 1.0], (len(q), 1)))
        tilt = np.degrees(np.arccos(np.clip(up[:, 2], -1, 1)))
        self.assertAlmostEqual(float(np.median(tilt)), 45.0, delta=1.0)
        self.assertTrue((up[:, 0] > 0).all())  # leaning east, down the slope

    def test_trees_stay_upright(self):
        q = self.result["lodgepole_pine"][:, 2:6].astype(np.float64)
        np.testing.assert_allclose(q[:, :2], 0.0, atol=1e-6)

    def test_saplings_marked(self):
        role = self.result["aspen_young"][:, npl.FIELDS.index("role")]
        self.assertTrue((role == npl.ROLE_SAPLING).all())
        role = self.result["lodgepole_pine"][:, npl.FIELDS.index("role")]
        self.assertTrue(((role == npl.ROLE_FULL) | (role == npl.ROLE_SAPLING)).all())
        self.assertTrue((role == npl.ROLE_SAPLING).any() and (role == npl.ROLE_FULL).any())


class _Plane:
    """Stands in for distant_mesh.Surface: z = 0.01 x + 2000 m, nan inside the square."""

    def __init__(self, half_m):
        self.half = half_m

    def z_m(self, x, y):
        x, y = np.asarray(x, np.float64), np.asarray(y, np.float64)
        return np.where(np.maximum(np.abs(x), np.abs(y)) >= self.half, 0.01 * x + 2000.0, np.nan)


def _pond(x, y):
    """Lake share: a pond 40 m across, past the east edge."""
    return ((np.abs(np.asarray(x) - 400.0) < 20.0) & (np.abs(np.asarray(y)) < 20.0)) * 1.0


class PastTheEdge(unittest.TestCase):
    """place_band (WILD-24) on a 1.2 km square of lodgepole, sagebrush and bare rock whose
    middle 400 m is the playable map, with a 400 m band of trees thinning over its last 200 m."""

    HALF_M = 200.0

    @classmethod
    def setUpClass(cls):
        from unittest import mock
        cls.inputs = npl.Inputs(*cls.classes_and_heights(), [], IDS, CELL_CM, (-60000.0, -60000.0))
        cls.surface = _Plane(cls.HALF_M)
        with mock.patch.object(npl, "BAND_M", 400.0), mock.patch.object(npl, "TREE_FADE_M", 200.0):
            cls.result = npl.place_band(cls.surface, cls.HALF_M, _pond, inputs=cls.inputs)

    @staticmethod
    def classes_and_heights():
        cls = np.full((N, N), IDS["lodgepole_pine"], np.uint8)
        cls[:, N // 2:] = IDS["sagebrush"]
        cls[N - 20:, :] = IDS["bare_rock"]
        return cls, np.full((N, N), 2000.0)

    def past(self, kind):
        rec = self.result[kind].astype(np.float64)
        return rec, np.maximum(np.abs(rec[:, 0]), np.abs(rec[:, 1])) / 100.0 - self.HALF_M

    def test_records_carry_their_ground_height(self):
        for kind, rec in self.result.items():
            self.assertEqual(rec.shape[1], len(npl.BAND_FIELDS), kind)
            if len(rec):
                want = self.surface.z_m(rec[:, 0] / 100.0, rec[:, 1] / 100.0) * 100.0
                np.testing.assert_allclose(rec[:, -1], want, atol=1.0)

    def test_only_past_the_edge(self):
        for kind in npl.KINDS:
            _, d = self.past(kind)
            self.assertTrue((d >= 0).all(), kind)

    def test_trees_thin_out_over_the_end_of_the_band(self):
        rec, d = self.past("lodgepole_pine")
        full = rec[:, npl.FIELDS.index("role")] == npl.ROLE_FULL
        self.assertGreater(int((full & (d < 100)).sum()), 300)
        self.assertLess(int((full & (d > 380)).sum()), int((full & (d < 20)).sum()) * 0.25)

    def test_what_cannot_be_seen_from_inside_is_left_out(self):
        rec, d = self.past("lodgepole_pine")
        sapling = rec[:, npl.FIELDS.index("role")] == npl.ROLE_SAPLING
        self.assertTrue((d[sapling] < npl.SAPLING_REACH_M).all())
        for kind, reach in npl.BAND_REACH_M.items():
            _, d = self.past(kind)
            self.assertTrue((d < reach).all(), kind)
        _, d = self.past("boulders")
        self.assertGreater(len(d), 0)

    def test_nothing_on_water(self):
        for kind in npl.KINDS:
            rec, _ = self.past(kind)
            self.assertFalse((_pond(rec[:, 0] / 100.0, rec[:, 1] / 100.0) > npl.BAND_WATER_MAX).any(), kind)

    def test_band_agrees_with_the_land_cover_and_the_distant_material(self):
        import prepare_landcover
        from unittest import mock
        self.assertEqual(npl.BAND_M, prepare_landcover.BAND_M)
        tools = os.path.dirname(os.path.abspath(__file__))
        unreal = mock.MagicMock()
        unreal.Paths.convert_relative_path_to_full.return_value = os.path.dirname(tools)
        with mock.patch.dict(sys.modules, {"unreal": unreal}):
            import build_distant
        self.assertEqual(build_distant.PARAMS["TreeBandM"], npl.BAND_M)
        self.assertEqual(build_distant.PARAMS["TreeFadeM"], npl.TREE_FADE_M)


@unittest.skipUnless((npl.GEN / "teton_terrain.json").exists(), "no SourceData/generated")
class RealInputs(unittest.TestCase):
    """Inputs.load on the committed SourceData/generated: heights and classes line up with
    the terrain's own landmarks and lakes (catches a flipped or shifted grid)."""

    @classmethod
    def setUpClass(cls):
        import json
        cls.inputs = npl.Inputs.load()
        cls.meta = json.loads((npl.GEN / "teton_terrain.json").read_text(encoding="utf-8"))

    def test_band_carries_the_edge_slopes_and_cliffs_outward(self):
        # Past the edge the slopes and the cliff zone (the scree's ground) are the edge cells',
        # not the smoother distant mesh's, so the rocks' density carries on across the edge.
        half = self.inputs.size_cm / 200.0
        band = npl.band_inputs(_Plane(half), inner=self.inputs)
        pad = (band.cells - self.inputs.cells) // 2
        k = int(npl.SLOPE_CARRY_M / (band.cell_cm / 100.0))
        rows = slice(pad, pad + self.inputs.cells)
        edge = self.inputs.slope_deg[:, :1]
        np.testing.assert_allclose(band.slope_deg[rows, pad - k:pad], np.repeat(edge, k, axis=1))
        zone = npl.cliff_zone(self.inputs)[:, :1]
        np.testing.assert_array_equal(band.zone[rows, pad - k:pad], np.repeat(zone, k, axis=1))

    def test_landmark_heights(self):
        for name, lm in self.meta["landmarks"].items():
            r, c = self.inputs.cell_index(lm["x_cm"], lm["y_cm"])
            with self.subTest(name):
                # A class cell is 10 m across; a summit reads a few metres off.
                self.assertLess(abs(self.inputs.elev_m[r, c] - lm["elevation_m"]), 10.0)

    def test_lakes_read_water(self):
        water = self.inputs.class_ids["water"]
        for lake in self.meta["lakes"]:
            poly = np.asarray(lake["outline_cm"], dtype=np.float64)
            # The inside point nearest the outline's mean (a lake can be crescent-shaped).
            lo, hi = poly.min(axis=0), poly.max(axis=0)
            gx, gy = np.meshgrid(np.linspace(lo[0], hi[0], 41), np.linspace(lo[1], hi[1], 41))
            x, y = gx.ravel(), gy.ravel()
            inside = npl.point_in_polygon(x, y, poly)
            # Keep points at least one class cell from the outline (the map's shore is ragged).
            edge = self.inputs.cell_cm
            for dx, dy in ((edge, 0), (-edge, 0), (0, edge), (0, -edge)):
                inside &= npl.point_in_polygon(x + dx, y + dy, poly)
            with self.subTest(lake["name"]):
                self.assertTrue(inside.any(), "no point a cell inside the outline")
                mean = poly.mean(axis=0)
                k = np.argmin(np.where(inside, np.hypot(x - mean[0], y - mean[1]), np.inf))
                self.assertEqual(int(self.inputs.class_at(x[k], y[k])), water)


if __name__ == "__main__":
    unittest.main()
