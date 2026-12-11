#!/usr/bin/env python3
"""Unit tests for distant_mesh.py: Tools/.venv/bin/python -I Tools/test_distant_mesh.py
(numpy, Pillow; the last class builds the whole mesh from SourceData/generated, about 10 s,
and writes nothing outside a temporary folder)."""
import math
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

    def test_finish_counts_triangles_folded_against_their_group(self):
        builder = dm.MeshBuilder()
        xy = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
        ids = builder.add(np.column_stack([xy, np.zeros(4)]), np.tile([0, 0, 1.0], (4, 1)),
                          np.zeros((4, 5)), np.zeros(4))
        builder.triangles(ids[[[0, 1, 2], [1, 3, 2]]])           # same winding: none folded
        self.assertEqual(builder.finish()["folded"], 0)
        builder.triangles(ids[[[0, 1, 2], [1, 2, 3], [0, 1, 3]]])  # the middle one winds back
        self.assertEqual(builder.finish()["folded"], 1)

    def test_inset_loop_moves_each_point_square_to_its_side(self):
        pts, t = dm.square_loop(100.0, 10.0)
        inner, index = dm.inset_loop(pts, t, 20.0, 100.0)
        self.assertEqual(len(index), len(pts))
        moved = inner[index] - pts
        dist = np.linalg.norm(moved, axis=1)
        side = np.abs(pts).max(axis=1) - 1e-9 > np.abs(pts).min(axis=1)  # not a corner point
        np.testing.assert_allclose(np.abs(inner).max(axis=1), 80.0)
        # Away from the corners straight in by 20; near them clamped onto the inner corner.
        along = 100.0 - np.minimum(np.abs(pts[:, 0]), np.abs(pts[:, 1]))
        np.testing.assert_allclose(dist[along >= 20.0], 20.0)
        self.assertTrue((dist[side] <= 20.0 * math.sqrt(2) + 1e-9).all())
        # In order round the loop; the last points, near the first corner, share its point.
        tail = index[np.argmax(index):]
        np.testing.assert_array_equal(np.unique(index), np.arange(len(inner)))
        self.assertTrue((np.diff(index[:np.argmax(index) + 1]) >= 0).all())
        self.assertTrue(((tail == tail[0]) | (tail == 0)).all())

    def test_smooth_loop_keeps_a_constant_and_wraps(self):
        np.testing.assert_allclose(dm.smooth_loop(np.full(50, 3.0), 4.0), 3.0)
        v = np.zeros(40)
        v[0] = 1.0
        s = dm.smooth_loop(v, 2.0)
        self.assertAlmostEqual(s.sum(), 1.0, places=9)
        self.assertAlmostEqual(s[1], s[-1], places=12)


class Imports(unittest.TestCase):
    def test_needs_only_numpy_and_pillow(self):
        # build_tetons.sh may run distant_mesh.py on the system python3: no scipy, tifffile,
        # scikit-image or imagecodecs (prepare_distant.py's and prepare_terrain.py's needs).
        import subprocess
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import distant_mesh; "
                "print(' '.join(sorted({m.split('.')[0] for m in sys.modules})))")
        out = subprocess.run([sys.executable, "-I", "-c", code, os.path.dirname(os.path.abspath(__file__))],
                             capture_output=True, text=True, check=True).stdout.split()
        for heavy in ("scipy", "tifffile", "skimage", "imagecodecs", "prepare_distant", "prepare_terrain"):
            self.assertNotIn(heavy, out)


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


class LandCover(unittest.TestCase):
    """The land cover colouring and the surface sampler (WILD-24)."""

    def test_class_shares_sum_to_one_and_follow_the_classes(self):
        ring = np.zeros((41, 41), np.uint8)
        ring[:, 21:] = 3
        sh = dm.class_shares(ring, 100.0, 400.0, 9, 10)
        np.testing.assert_allclose(sh.sum(-1), 1.0, atol=1e-9)
        self.assertEqual(sh[4, 0, 0], 1.0)       # far west: all class 0
        self.assertEqual(sh[4, 8, 3], 1.0)       # far east: all class 3
        self.assertTrue(0.0 < sh[4, 4, 3] < 1.0)  # the sample on the boundary mixes both

    def test_mix_classes_weights_each_class_table(self):
        ne = int(round((dm.FIT_ELEV_M[1] - dm.FIT_ELEV_M[0]) / dm.FIT_ELEV_M[2]))
        ns = int(round((dm.FIT_SLOPE_DEG[1] - dm.FIT_SLOPE_DEG[0]) / dm.FIT_SLOPE_DEG[2]))
        tables = np.zeros((2, ne, ns, 2))
        tables[0, ..., 0] = 1.0
        tables[1, ..., 1] = 1.0
        out = dm.mix_classes(tables, np.array([[0.25, 0.75]]), np.array([2500.0]), np.array([10.0]))
        np.testing.assert_allclose(out, [[0.25, 0.75]])

    def test_fit_weighted_averages_and_fills_thin_bins(self):
        elev = np.array([2000.0, 2000.0, 3000.0])
        slope = np.zeros(3)
        sums = np.array([[2.0], [4.0], [9.0]])
        counts = np.array([2.0, 2.0, 1.0])
        table, count = dm.fit_weighted(elev, slope, sums, counts, 4)
        e = dm.bin_index(np.array([2000.0, 3000.0]), dm.FIT_ELEV_M)
        self.assertAlmostEqual(table[e[0], 0, 0], 1.5)   # (2 + 4) / (2 + 2)
        self.assertAlmostEqual(table[e[1], 0, 0], 1.5)   # one cell is too few: the nearest full bin
        self.assertIsNone(dm.fit_weighted(elev, slope, sums, counts, 100)[0])

    def test_surface_gives_the_triangles_height_outside_only(self):
        # A ring of two triangles per 10 m quad around a 20 m square, on the plane z = x + 2y.
        xs = np.arange(-30.0, 31.0, 10.0)
        gx, gy = np.meshgrid(xs, xs)
        pos = np.stack([gx.ravel(), gy.ravel(), (gx + 2 * gy).ravel()], 1) * 100.0
        n = len(xs)
        tris = []
        for r in range(n - 1):
            for c in range(n - 1):
                a, b, d, e = r * n + c, r * n + c + 1, (r + 1) * n + c, (r + 1) * n + c + 1
                tris += [(a, b, e), (a, e, d)]
        surf = dm.Surface(pos, np.array(tris), 10.0, 20.0, bucket_m=7.0)
        x = np.array([-25.0, 13.3, 0.0, 29.9, 2.0])
        y = np.array([4.0, -17.7, -12.5, 29.9, 2.0])
        z = surf.z_m(x, y)
        np.testing.assert_allclose(z[:4], x[:4] + 2 * y[:4], atol=1e-9)
        self.assertTrue(np.isnan(z[4]), "inside the square there is no surface")

    def test_edge_cover_strips_tile_the_band_once(self):
        half, width, step = 100.0, 20.0, 2.5
        hits = {}
        for _, x0, y0, nx, ny in dm.edge_cover_strips(half, width, step):
            for j in range(ny):
                for i in range(nx):
                    key = (round(x0 + i * step, 3), round(y0 + j * step, 3))
                    hits[key] = hits.get(key, 0) + 1
        pts = np.array(list(hits))
        reach = np.abs(pts).max(axis=1)
        self.assertTrue(((reach >= half - 1e-9) & (reach <= half + width + 1e-9)).all())
        n_side = int(round(2 * (half + width) / step)) + 1
        n_hole = int(round(2 * half / step)) - 1
        self.assertEqual(len(hits), n_side * n_side - n_hole * n_hole)
        # North and south carry the corners; the edge lines of west and east meet them once.
        self.assertTrue(all(v <= 2 for v in hits.values()))

    def test_edge_cover_file_round_trip(self):
        strips = [(name, x0, y0, nx, ny, np.arange(nx * ny, dtype=np.float32).reshape(ny, nx),
                   np.full((ny, nx, 3), 7, np.uint8)) for name, x0, y0, nx, ny in dm.edge_cover_strips(50.0, 10.0, 2.5)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "e.bin"
            dm.write_edge_cover(strips, 50.0, path)
            (half, width, step), back = dm.read_edge_cover(path)
        self.assertEqual((half, width, step), (5000.0, dm.EDGE_COVER_M * 100, dm.EDGE_COVER_STEP_M * 100))
        self.assertEqual(len(back), 4)
        for (_, x0, y0, nx, ny, z, cov), (bx0, by0, bnx, bny, bz, bcov) in zip(strips, back):
            self.assertEqual((bx0, by0, bnx, bny), (x0 * 100, y0 * 100, nx, ny))
            np.testing.assert_array_equal(bz, z)
            np.testing.assert_array_equal(bcov, cov)


class Build(unittest.TestCase):
    """The whole mesh from the committed SourceData/generated files."""

    @classmethod
    def setUpClass(cls):
        cls.mesh = dm.build()
        cls.playable = dm.Playable()

    def test_no_triangle_folds_over_its_neighbours(self):
        # Counted in finish() before orient_up turns every triangle to face up.
        self.assertEqual(self.mesh["folded"], 0)

    def test_mesh_is_a_closed_ring_facing_up(self):
        pos, tris = self.mesh["pos"], self.mesh["tris"]
        self.assertTrue(np.isfinite(pos).all())
        self.assertEqual(len(np.unique(tris)), len(pos), "every vertex is in a triangle")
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
        # Against the raw heightmap file, not Playable: on dry land the rim is the heightmap's
        # own height; where it is higher it is a lake's flat water level.
        pos = self.mesh["pos"] / 100
        land = _Heightmap()
        on_rim = np.isclose(np.abs(pos[:, :2]).max(axis=1), land.half)
        x, y, z = pos[on_rim].T
        vertex = land.vertex(x, y)
        self.assertTrue((z >= vertex - 1e-3).all())
        dry = np.abs(z - vertex) < 1e-3
        self.assertGreater(dry.mean(), 0.85)
        levels = np.unique(np.round(z[~dry], 2))
        self.assertLess(len(levels), 12, "the rim above the ground lies on a few flat lake levels")

    def test_strip_under_the_landscape_stays_under_it(self):
        # Every point of every triangle with a vertex inside the square (the curtain and the
        # apron), on a 6 x 6 barycentric lattice, against the landscape's bilinear surface.
        pos = self.mesh["pos"] / 100
        land = _Heightmap()
        inside = np.abs(pos[:, :2]).max(axis=1) < land.half - 1e-6
        tris = self.mesh["tris"][inside[self.mesh["tris"]].any(axis=1)]
        self.assertGreater(len(tris), 0)
        p = pos[tris]
        rim_top = np.maximum(p[:, :, 2].max(axis=1), -1e9)   # highest corner of each triangle
        k = 6
        for i in range(k + 1):
            for j in range(k + 1 - i):
                a, b = i / k, j / k
                pt = p[:, 0] * (1 - a - b) + p[:, 1] * a + p[:, 2] * b
                depth = land.half - np.abs(pt[:, :2]).max(axis=1)
                ground = land.surface(pt[:, 0], pt[:, 1])
                deep = depth >= dm.CURTAIN_M - 1e-6
                # Past the curtain: APRON_DROP_M under the ground.
                self.assertLessEqual(float((pt[deep, 2] - ground[deep]).max(initial=-1e9)), -dm.APRON_DROP_M + 1e-3)
                # In the curtain: under the ground, or (in a lake) under the water level at the edge.
                top = np.maximum(ground[~deep], np.where(rim_top[~deep] > ground[~deep] + 1e-3, rim_top[~deep], -1e9))
                self.assertLessEqual(float((pt[~deep, 2] - top).max(initial=-1e9)), 0.01)

    def test_first_ring_meets_the_rim_without_a_step(self):
        # The height change from the rim to the first ring's inner loop is the 100 m data's
        # change over that gap, within 0.25 m (it was up to 55 m before the residual).
        import distant_grids
        pos = self.mesh["pos"] / 100
        half = self.playable.half
        loop = np.isclose(np.abs(pos[:, :2]).max(axis=1), dm.RINGS[0][1])
        x, y = pos[loop, 0], pos[loop, 1]
        rim_xy, rim_z = self.mesh["rim"]
        t = dm.rim_param(x, y, half)
        rx, ry = dm.loop_value_at(rim_xy[:, 0], t), dm.loop_value_at(rim_xy[:, 1], t)
        z = pos[loop, 2] + dm.curvature_drop_m(x, y, half) + self.playable.ref
        _, levels = distant_grids.load_levels()
        cell, n, h, _ = levels[0]
        step = (z - dm.loop_value_at(rim_z, t)) - (dm.sample_level(h, n, cell, x, y) - dm.sample_level(h, n, cell, rx, ry))
        self.assertLess(float(np.abs(step).max()), 0.25)

    def test_ground_values_are_weights(self):
        col = self.mesh["col"]
        self.assertEqual(col.shape[1], len(dm.CHANNELS))
        np.testing.assert_allclose(col[:, :4].sum(1), 1.0, atol=0.02)

    def test_colours_follow_the_land_cover(self):
        # Past the rim's fade, forest classes carry more forest share than sagebrush and
        # meadow, and only land cover or a real snowline puts snow on the mesh.
        import distant_grids
        _, (cell, n, ring), _ = distant_grids.load_landcover()
        pos = self.mesh["pos"] / 100
        col = self.mesh["col"]
        x, y = pos[:, 0], pos[:, 1]
        far = np.abs(pos[:, :2]).max(axis=1) > self.playable.half + dm.COVER_FADE_M
        c = np.clip(np.rint(x / cell + (n - 1) / 2).astype(int), 0, n - 1)
        r = np.clip(np.rint(y / cell + (n - 1) / 2).astype(int), 0, n - 1)
        cls = ring[r, c]
        forest = col[far & np.isin(cls, [1, 2]), 4].mean()
        open_ground = col[far & np.isin(cls, [4, 5]), 4].mean()
        self.assertGreater(forest, open_ground + 0.3)
        # The plants: sagebrush flats carry sage, meadows grass, forests little of either.
        sage, meadow, trees = (col[far & np.isin(cls, k)][:, 5:7].mean(0) for k in ([4], [5], [1, 2]))
        self.assertGreater(sage[1], meadow[1] + 0.2)
        self.assertGreater(meadow[0], trees[0] + 0.2)
        self.assertGreater(sage[1], trees[1] + 0.3)
        elev =pos[:, 2] + dm.curvature_drop_m(x, y, self.playable.half) + self.playable.ref
        # The playable map's snowline is 3050 m, up to 225 m lower in places, blended over 140 m.
        low = far & (elev < 2700.0) & (cls != 8)
        self.assertLess(float(col[low, 3].max()), 0.02, "no snow below the snowline unless the land cover says so")
        near_line = far & (elev >= 2700.0) & (elev < 2900.0) & (cls != 8)
        self.assertLess(float(col[near_line, 3].mean()), 0.01)

    def test_edge_cover_samples_sit_on_the_mesh(self):
        half = self.playable.half
        surf = dm.Surface(self.mesh["pos"], self.mesh["tris"], half, dm.EDGE_COVER_M + 10.0)
        strips = dm.edge_cover(surf)
        self.assertEqual([s[0] for s in strips], ["north", "south", "west", "east"])
        for name, x0, y0, nx, ny, z, cov in strips:
            with self.subTest(strip=name):
                self.assertTrue(np.isfinite(z).all())
                self.assertEqual(cov.shape, (ny, nx, 3))
                # The edge line itself: the rim's own heights.
                rim_xy, rim_z = self.mesh["rim"]
                if name in ("north", "south"):
                    row = ny - 1 if name == "north" else 0
                    xs = x0 + np.arange(nx) * dm.EDGE_COVER_STEP_M
                    keep = np.abs(xs) <= half
                    t = dm.rim_param(xs[keep], np.full(keep.sum(), y0 + row * dm.EDGE_COVER_STEP_M), half)
                    want = dm.loop_value_at(rim_z, t) - self.playable.ref
                    np.testing.assert_allclose(z[row, keep] / 100.0, want, atol=0.05)
                self.assertGreater(int(cov[..., 0].max()), 100, "some grass grows past every edge")

    def test_write_read_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.bin"
            nv, nt = dm.write(self.mesh, path)
            vert, tris = dm.read(path)
            self.assertEqual((len(vert), len(tris)), (nv, nt))
            np.testing.assert_allclose(vert["p"], self.mesh["pos"], rtol=1e-6, atol=0.01)
            np.testing.assert_array_equal(tris, self.mesh["tris"])
            tol = 0.5 / 255 + 1e-9
            np.testing.assert_allclose(vert["g"][:, :5] / 255, self.mesh["col"][:, :5], atol=tol)
            np.testing.assert_allclose(vert["g"][:, 5] / 255, self.mesh["water"], atol=tol)
            np.testing.assert_allclose(vert["g"][:, 6:8] / 255, self.mesh["col"][:, 5:7], atol=tol)
            self.assertEqual(path.stat().st_size, 12 + nv * 32 + nt * 12)


class _Heightmap:
    """The playable heightmap straight from SourceData/generated (metres, Z = 0 at ref_elev)."""

    def __init__(self):
        import json
        meta = json.loads((dm.GEN / "teton_terrain.json").read_text(encoding="utf-8"))
        n = meta["verts"]
        raw = np.fromfile(dm.GEN / meta["heightmap"], dtype="<u2").reshape(n, n).astype(np.float64)
        self.h = meta["zmin_m"] + raw / 65535.0 * (meta["zmax_m"] - meta["zmin_m"]) - meta["ref_elev_m"]
        self.n, self.quad, self.half = n, meta["quad_m"], meta["size_m"] / 2

    def vertex(self, x, y):
        c = np.rint((np.asarray(x) + self.half) / self.quad).astype(np.int64)
        r = np.rint((np.asarray(y) + self.half) / self.quad).astype(np.int64)
        return self.h[np.clip(r, 0, self.n - 1), np.clip(c, 0, self.n - 1)]

    def surface(self, x, y):
        c = (np.asarray(x) + self.half) / self.quad
        r = (np.asarray(y) + self.half) / self.quad
        c0 = np.clip(np.floor(c).astype(np.int64), 0, self.n - 2)
        r0 = np.clip(np.floor(r).astype(np.int64), 0, self.n - 2)
        fc, fr = np.clip(c - c0, 0, 1), np.clip(r - r0, 0, 1)
        h = self.h
        return ((h[r0, c0] * (1 - fc) + h[r0, c0 + 1] * fc) * (1 - fr)
                + (h[r0 + 1, c0] * (1 - fc) + h[r0 + 1, c0 + 1] * fc) * fr)


def _edge_counts(tris):
    e = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    keys, counts = np.unique(e, axis=0, return_counts=True)
    return {tuple(k): int(c) for k, c in zip(keys, counts)}


if __name__ == "__main__":
    unittest.main()
