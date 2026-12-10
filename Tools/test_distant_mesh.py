#!/usr/bin/env python3
"""Unit tests for distant_mesh.py: Tools/.venv/bin/python -I Tools/test_distant_mesh.py
(numpy, Pillow; the last class builds the whole mesh from SourceData/generated, about 10 s,
and writes nothing outside a temporary folder)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import distant_mesh as dm  # noqa: E402


class Loops(unittest.TestCase):
    def test_square_loop_runs_clockwise_from_the_north_west_corner(self):
        pts, t = dm.square_loop(100.0, 25.0)
        self.assertEqual(len(pts), 32)
        np.testing.assert_allclose(pts[0], [-100, -100])
        np.testing.assert_allclose(pts[8], [100, -100])     # north-east corner
        np.testing.assert_allclose(pts[16], [100, 100])     # south-east
        self.assertTrue((np.diff(t) > 0).all())
        steps = np.linalg.norm(np.diff(np.vstack([pts, pts[:1]]), axis=0), axis=1)
        np.testing.assert_allclose(steps, 25.0)

    def test_square_loop_needs_whole_steps(self):
        with self.assertRaises(ValueError):
            dm.square_loop(100.0, 30.0)

    def test_zipper_uses_every_edge_of_both_loops_once(self):
        a, ta = dm.square_loop(100.0, 10.0)
        b, tb = dm.square_loop(150.0, 50.0)
        z = dm.zipper(ta, tb)
        self.assertEqual(len(z), len(ta) + len(tb))
        builder = dm.MeshBuilder()
        ia = builder.add(np.column_stack([a, np.zeros(len(a))]), np.tile([0, 0, 1.0], (len(a), 1)),
                         np.zeros((len(a), 5)), np.zeros(len(a)))
        ib = builder.add(np.column_stack([b, np.zeros(len(b))]), np.tile([0, 0, 1.0], (len(b), 1)),
                         np.zeros((len(b), 5)), np.zeros(len(b)))
        dm.stitch(builder, ia, ta, ib, tb)
        mesh = builder.finish()
        edges = _edge_counts(mesh["tris"])
        boundary = [e for e, k in edges.items() if k == 1]
        self.assertEqual(len(boundary), len(a) + len(b))
        self.assertTrue(all(k <= 2 for k in edges.values()))

    def test_orient_up_gives_unreal_up_facing_winding(self):
        xy = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
        for tri in ([0, 1, 2], [0, 2, 1]):
            out, _ = dm.orient_up(np.array([tri]), xy)
            p = np.column_stack([xy, np.zeros(3)])[out[0]]
            # Unreal's face normal: (P2 - P0) x (P1 - P0); +Z is up.
            self.assertGreater(np.cross(p[2] - p[0], p[1] - p[0])[2], 0)

    def test_smooth_loop_keeps_a_constant_and_wraps(self):
        np.testing.assert_allclose(dm.smooth_loop(np.full(50, 3.0), 4.0), 3.0)
        v = np.zeros(40)
        v[0] = 1.0
        s = dm.smooth_loop(v, 2.0)
        self.assertAlmostEqual(s.sum(), 1.0, places=9)
        self.assertAlmostEqual(s[1], s[-1], places=12)


class Shape(unittest.TestCase):
    def test_curvature_drop(self):
        self.assertEqual(float(dm.curvature_drop_m(5000.0, -9000.0, 10000.0)), 0.0)
        d = 90000.0
        self.assertAlmostEqual(float(dm.curvature_drop_m(10000.0 + d, 0.0, 10000.0)),
                               d * d / (2 * dm.EARTH_RADIUS_M), places=6)

    def test_rim_param_matches_square_loop(self):
        pts, t = dm.square_loop(1000.0, 50.0)
        out = pts * 1.5   # points further out along the same rays
        np.testing.assert_allclose(dm.rim_param(pts[:, 0], pts[:, 1], 1000.0) % 4, t, atol=1e-9)
        self.assertTrue(np.isfinite(dm.rim_param(out[:, 0], out[:, 1], 1000.0)).all())


class Ground(unittest.TestCase):
    def test_layer_weights_sum_to_one_and_follow_the_rules(self):
        rng = np.random.default_rng(3)
        n = 400
        x, y = rng.uniform(-9000, 9000, n), rng.uniform(-9000, 9000, n)
        cls = np.zeros((n, 4))
        flat = np.ones(n)
        w = dm.layer_weights(np.full(n, 2000.0), flat, cls, x, y)
        np.testing.assert_allclose(w.sum(-1), 1.0, atol=1e-12)
        self.assertLess(w[:, 2:].max(), 0.01)                 # low and flat: no rock, no snow
        high = dm.layer_weights(np.full(n, 3700.0), flat, cls, x, y)
        self.assertGreater(high[:, 3].mean(), 0.9)            # high and flat: snow
        steep = dm.layer_weights(np.full(n, 2000.0), np.full(n, 0.5), cls, x, y)
        self.assertGreater(steep[:, 2].mean(), 0.9)           # steep: rock

    def test_noise_is_in_range_and_repeatable(self):
        x = np.linspace(-500, 500, 1001)
        v = dm.fbm(x / 40.0, x / 33.0, 4)
        self.assertTrue(((v >= 0) & (v <= 1)).all())
        np.testing.assert_array_equal(v, dm.fbm(x / 40.0, x / 33.0, 4))

    def test_fit_table_fills_thin_bins_from_the_nearest_elevation(self):
        elev = np.concatenate([np.full(40, 2050.0), np.full(40, 3550.0)])
        slope = np.full(80, 2.0)
        values = np.zeros((80, 5))
        values[:40, 0] = 1.0     # low: grass
        values[40:, 3] = 1.0     # high: snow
        table, count = dm.fit_table(elev, slope, values, np.ones(80, bool))
        hi = dm.bin_index(3550.0, dm.FIT_ELEV_M)
        # A steep bin at 3500 m (no data) takes the flat 3500 m bin, not a low one.
        self.assertEqual(table[hi, dm.bin_index(40.0, dm.FIT_SLOPE_DEG), 3], 1.0)
        self.assertEqual(table[dm.bin_index(1950.0, dm.FIT_ELEV_M), 0, 0], 1.0)


class Build(unittest.TestCase):
    """The whole mesh from the committed SourceData/generated files."""

    @classmethod
    def setUpClass(cls):
        cls.mesh = dm.build()
        cls.playable = dm.Playable()

    def test_mesh_is_a_closed_ring_facing_up(self):
        pos, tris = self.mesh["pos"], self.mesh["tris"]
        self.assertTrue(np.isfinite(pos).all())
        p = pos[tris]
        normal_z = np.cross(p[:, 2] - p[:, 0], p[:, 1] - p[:, 0])[:, 2]
        self.assertTrue((normal_z > 0).all())
        edges = _edge_counts(tris)
        self.assertTrue(all(k <= 2 for k in edges.values()))
        boundary = np.array([e for e, k in edges.items() if k == 1])
        reach = np.abs(pos[boundary.ravel(), :2] / 100).max(axis=1)
        half = self.playable.half
        inner = np.isclose(reach, half - dm.APRON_M)
        outer = np.isclose(reach, dm.SKIRT[-1][0])
        self.assertTrue((inner | outer).all(), "open edges only at the apron and the skirt's end")

    def test_rim_sits_on_the_playable_edge(self):
        pos = self.mesh["pos"] / 100
        half = self.playable.half
        on_rim = np.isclose(np.abs(pos[:, :2]).max(axis=1), half)
        xy = pos[on_rim, :2]
        r, c = self.playable.index(xy[:, 0], xy[:, 1])
        want = self.playable.elev(r, c) - self.playable.ref
        level = self.playable.lake_level(xy[:, 0], xy[:, 1])
        want = np.where(np.isnan(level), want, np.maximum(want, np.nan_to_num(level) - self.playable.ref))
        np.testing.assert_allclose(pos[on_rim, 2], want, atol=1e-3)

    def test_ground_values_are_weights(self):
        col = self.mesh["col"]
        self.assertEqual(col.shape[1], len(dm.CHANNELS))
        np.testing.assert_allclose(col[:, :4].sum(1), 1.0, atol=0.02)

    def test_write_read_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.bin"
            nv, nt = dm.write(self.mesh, path)
            vert, tris = dm.read(path)
            self.assertEqual((len(vert), len(tris)), (nv, nt))
            np.testing.assert_allclose(vert["p"], self.mesh["pos"], rtol=1e-6, atol=0.01)
            np.testing.assert_array_equal(tris, self.mesh["tris"])
            np.testing.assert_allclose(vert["g"][:, :5] / 255, self.mesh["col"], atol=0.5 / 255 + 1e-9)
            self.assertEqual(path.stat().st_size, 12 + nv * 32 + nt * 12)


def _edge_counts(tris):
    e = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    keys, counts = np.unique(e, axis=0, return_counts=True)
    return {tuple(k): int(c) for k, c in zip(keys, counts)}


if __name__ == "__main__":
    unittest.main()
