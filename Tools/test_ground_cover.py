#!/usr/bin/env python3
"""Unit tests for ground_cover.py: python3 Tools/test_ground_cover.py (needs numpy, Pillow)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ground_cover as gc  # noqa: E402
import nature_placement as npl  # noqa: E402

IDS = {"nodata": 0, "lodgepole_pine": 1, "spruce_fir": 2, "aspen": 3, "sagebrush": 4, "meadow": 5,
       "willow_wetland": 6, "bare_rock": 7, "snow": 8, "water": 9}
CELL_CM = 1000.0
N = 100  # 1 km square test map
VERTEX_CM = 250.0  # the landscape's vertex spacing: Unreal evaluates the grass map there


def synthetic():
    """Meadow, with a sagebrush west half, a lodgepole stand, a bare-rock strip, a water
    strip (no lake) and a diamond-shaped lake in the meadow."""
    cls = np.full((N, N), IDS["meadow"], np.uint8)
    cls[:, :30] = IDS["sagebrush"]
    cls[30:50, 10:20] = IDS["lodgepole_pine"]
    cls[80:, :] = IDS["bare_rock"]
    cls[60:66, :] = IDS["water"]
    lake = [(70000.0, 10000.0), (90000.0, 30000.0), (70000.0, 50000.0), (50000.0, 30000.0)]
    return gc.Grid(cls, IDS, [lake], CELL_CM, (0.0, 0.0))


def points_in(poly, n, rng):
    lo, hi = poly.min(axis=0), poly.max(axis=0)
    x = rng.uniform(lo[0], hi[0], n * 4)
    y = rng.uniform(lo[1], hi[1], n * 4)
    keep = npl.point_in_polygon(x, y, poly)
    return x[keep][:n], y[keep][:n]


def points_near_outside(poly, dist_cm, n, rng):
    """Up to n random points outside the outline, within dist_cm of it."""
    a, b = poly, np.roll(poly, -1, axis=0)
    ab = b - a
    length2 = np.maximum((ab ** 2).sum(axis=1), 1e-9)
    # Candidates: random points on the outline (by length), moved up to dist_cm in any direction.
    seg = rng.choice(len(poly), n * 3, p=np.sqrt(length2) / np.sqrt(length2).sum())
    along = rng.uniform(0.0, 1.0, n * 3)
    ang = rng.uniform(0.0, 2.0 * np.pi, n * 3)
    r = dist_cm * np.sqrt(rng.uniform(0.0, 1.0, n * 3))
    x = a[seg, 0] + along * ab[seg, 0] + r * np.cos(ang)
    y = a[seg, 1] + along * ab[seg, 1] + r * np.sin(ang)
    px = x[:, None] - a[None, :, 0]
    py = y[:, None] - a[None, :, 1]
    t = np.clip((px * ab[None, :, 0] + py * ab[None, :, 1]) / length2[None], 0.0, 1.0)
    d = np.hypot(px - t * ab[None, :, 0], py - t * ab[None, :, 1]).min(axis=1)
    keep = (d <= dist_cm) & ~npl.point_in_polygon(x, y, poly)
    return x[keep][:n], y[keep][:n]


def vertex_values(tex, grid, x, y):
    """The grass weight Unreal interpolates between the four landscape vertices around
    each point, each vertex reading the texture bilinearly."""
    x0 = np.floor(x / VERTEX_CM) * VERTEX_CM
    y0 = np.floor(y / VERTEX_CM) * VERTEX_CM
    corners = [gc.sample_bilinear(tex, grid, x0 + dx, y0 + dy) for dx in (0, VERTEX_CM) for dy in (0, VERTEX_CM)]
    return np.max(corners, axis=0)


class Synthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grid = synthetic()
        cls.layers, cls.cover = gc.build(cls.grid)

    def test_size_and_padding(self):
        self.assertEqual(self.layers.shape, (gc.GROUND_TEXELS, gc.GROUND_TEXELS, 4))
        self.assertEqual(self.cover.shape, (gc.GROUND_TEXELS, gc.GROUND_TEXELS, 4))
        self.assertEqual(self.layers.dtype, np.uint8)
        # Padding repeats the last row and column.
        np.testing.assert_array_equal(self.layers[N - 1, 50], self.layers[gc.GROUND_TEXELS - 1, 50])
        np.testing.assert_array_equal(self.cover[50, N - 1], self.cover[50, gc.GROUND_TEXELS - 1])

    def test_class_values_away_from_edges(self):
        meadow = self.cover[15, 50]  # row 15, col 50: meadow, far from the lake and other classes
        np.testing.assert_allclose(meadow[:3] / 255.0, gc.COVER["meadow"], atol=0.01)
        self.assertEqual(meadow[3], 0)
        sage = self.cover[15, 10]
        np.testing.assert_allclose(sage[:3] / 255.0, gc.COVER["sagebrush"], atol=0.01)
        rock = self.layers[92, 50]
        np.testing.assert_allclose(rock / 255.0, gc.LAYERS["bare_rock"], atol=0.01)
        self.assertGreater(self.layers[15, 50, 2], self.layers[15, 10, 2])  # meadow grassier than sage

    def test_forest_floor(self):
        # Alpha is the forest share: 1 under the lodgepole stand, 0 on the open sagebrush.
        self.assertEqual(self.cover[40, 15, 3], 255)
        self.assertEqual(self.cover[15, 10, 3], 0)

    def test_edges_blend(self):
        # Across the sagebrush/meadow edge (column 30) the sagebrush cover falls over a few cells.
        row = self.cover[15, 25:36, 2].astype(int)
        self.assertTrue(np.all(np.diff(row) <= 0))
        self.assertGreater(row[0], 200)
        self.assertLess(row[-1], 40)
        self.assertGreater(len(set(row.tolist())), 4)

    def test_bare_shore(self):
        # Water cells outside any lake outline: no cover, shore layer set.
        self.assertTrue(np.all(self.cover[60:66, :, :3] == 0))
        self.assertGreater(self.layers[63, 50, 3], 200)  # a 6-cell strip, blurred at its edges

    def test_nothing_in_the_lake(self):
        rng = np.random.default_rng(1)
        x, y = points_in(self.grid.lakes[0], 2000, rng)
        self.assertGreater(len(x), 1000)
        self.assertEqual(gc.sample_bilinear(self.cover, self.grid, x, y)[:, :3].max(), 0.0)
        self.assertEqual(vertex_values(self.cover, self.grid, x, y)[:, :3].max(), 0.0)
        # ... and the outline's own vertices.
        poly = self.grid.lakes[0]
        self.assertEqual(gc.sample_bilinear(self.cover, self.grid, poly[:, 0], poly[:, 1])[:, :3].max(), 0.0)

    def test_lake_margin(self):
        # The cover the material samples is zero up to 20 m outside the outline.
        x, y = points_near_outside(self.grid.lakes[0], 2000.0, 3000, np.random.default_rng(2))
        self.assertGreater(len(x), 2000)
        self.assertEqual(gc.sample_bilinear(self.cover, self.grid, x, y)[:, :3].max(), 0.0)

    def test_cover_returns_past_the_clearing(self):
        # 70 m east of the lake's east corner (90000, 30000) the meadow cover is back.
        v = gc.sample_bilinear(self.cover, self.grid, np.array([97000.0]), np.array([30000.0]))[0]
        self.assertGreater(v[0], 0.9)


class LakeCheck(unittest.TestCase):
    def test_no_clusters_fails(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "cover_clusters.bin").write_bytes(b"")
            (Path(d) / "cover_clusters.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                gc.check_lakes(Path(d))

    def test_boxes_touching(self):
        square = np.array([(0, 0), (10, 0), (10, 10), (0, 10)], float)
        boxes = np.array([
            (2, 2, 3, 3),      # inside
            (-5, -5, 15, 15),  # contains the polygon
            (9, 4, 12, 5),     # straddles an edge
            (11, 11, 12, 12),  # outside
            (-3, 4, -1, 6),    # outside, level with it
        ], float)
        touching, inside = gc.boxes_vs_polygon(boxes, square)
        self.assertEqual(touching.tolist(), [True, True, True, False, False])
        self.assertEqual(inside.tolist(), [True, False, False, False, False])


class RealMap(unittest.TestCase):
    """On the committed SourceData/generated: nothing grows inside any of the lake outlines."""

    @classmethod
    def setUpClass(cls):
        cls.grid = gc.Grid.load()
        cls.layers, cls.cover = gc.build(cls.grid)

    def test_lakes(self):
        self.assertEqual(len(self.grid.lakes), 14)
        rng = np.random.default_rng(5)
        for i, poly in enumerate(self.grid.lakes):
            x, y = points_in(poly, 3000, rng)
            x = np.concatenate([x, poly[:, 0]])
            y = np.concatenate([y, poly[:, 1]])
            with self.subTest(lake=i):
                self.assertEqual(gc.sample_bilinear(self.cover, self.grid, x, y)[:, :3].max(), 0.0)
                self.assertEqual(vertex_values(self.cover, self.grid, x, y)[:, :3].max(), 0.0)

    def test_lake_margins(self):
        # Zero cover up to 20 m outside every outline, as the material samples it.
        rng = np.random.default_rng(6)
        for i, poly in enumerate(self.grid.lakes):
            x, y = points_near_outside(poly, 2000.0, 3000, rng)
            with self.subTest(lake=i):
                self.assertGreater(len(x), 1000)
                self.assertEqual(gc.sample_bilinear(self.cover, self.grid, x, y)[:, :3].max(), 0.0)

    def test_classes_present(self):
        cells = self.grid.cells
        cover = self.cover[:cells, :cells, :3]
        for ch, name in enumerate(("grass", "wildflowers", "sagebrush")):
            with self.subTest(kind=name):
                self.assertGreater((cover[..., ch] > 128).mean(), 0.02)


if __name__ == "__main__":
    unittest.main()
