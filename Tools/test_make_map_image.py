#!/usr/bin/env python3
"""Unit tests for make_map_image.py: python3 Tools/test_make_map_image.py (needs numpy, Pillow)."""
import json
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_map_image as mm  # noqa: E402


def synthetic_terrain(verts=65, quad_cm=250.0):
    """A small landscape centred on the origin with one square lake in its north-west quarter."""
    side = (verts - 1) * quad_cm
    half = side / 2
    lake = [[-half + 0.1 * side, -half + 0.1 * side], [-half + 0.4 * side, -half + 0.1 * side],
            [-half + 0.4 * side, -half + 0.4 * side], [-half + 0.1 * side, -half + 0.4 * side]]
    return {
        "verts": verts,
        "scale": [quad_cm, quad_cm, 100.0],
        "location_cm": [-half, -half, 0.0],
        "ref_elev_m": 2000.0,
        "lakes": [{"outline_cm": lake}],
        "landmarks": {"SouthEastPeak": {"x_cm": half * 0.5, "y_cm": half * 0.5}},
    }


class Coordinates(unittest.TestCase):
    def setUp(self):
        self.frame = mm.Frame(-1016000.0, -1016000.0, 2032000.0)

    def test_corners(self):
        u, v = self.frame.world_to_uv(-1016000.0, -1016000.0)
        self.assertEqual((float(u), float(v)), (0.0, 0.0))
        u, v = self.frame.world_to_uv(1016000.0, 1016000.0)
        self.assertEqual((float(u), float(v)), (1.0, 1.0))
        u, v = self.frame.world_to_uv(0.0, 0.0)
        self.assertEqual((float(u), float(v)), (0.5, 0.5))

    def test_round_trip(self):
        rng = np.random.default_rng(1)
        x = rng.uniform(-1016000, 1016000, 100)
        y = rng.uniform(-1016000, 1016000, 100)
        bx, by = self.frame.uv_to_world(*self.frame.world_to_uv(x, y))
        np.testing.assert_allclose(bx, x, atol=1e-6)
        np.testing.assert_allclose(by, y, atol=1e-6)

    def test_pixels(self):
        # East is +X (right), south is +Y (down).
        px, py = self.frame.world_to_px(1016000.0, -1016000.0, 2048)
        self.assertEqual((float(px), float(py)), (2048.0, 0.0))

    def test_frame_from_committed_terrain(self):
        terrain = json.loads((mm.GEN / "teton_terrain.json").read_text(encoding="utf-8"))
        frame = mm.Frame.from_terrain(terrain)
        self.assertEqual((frame.min_x, frame.min_y, frame.size), (-1016000.0, -1016000.0, 2032000.0))

    def test_label_text(self):
        self.assertEqual(mm.label_text("JennyLakeEastShore"), "Jenny Lake East Shore")
        self.assertEqual(mm.label_text("GrandTeton"), "Grand Teton")
        self.assertEqual(mm.label_text("Lake12"), "Lake 12")


class Grids(unittest.TestCase):
    def test_bilinear_on_a_plane_is_exact(self):
        rows, cols = np.mgrid[0:9, 0:9].astype(np.float32)
        plane = 3.0 * cols + 5.0 * rows + 1.0
        fx = np.array([0.0, 2.5, 7.25, 8.0])
        fy = np.array([0.0, 1.5, 6.75, 8.0])
        np.testing.assert_allclose(mm.sample_bilinear(plane, fx, fy), 3 * fx + 5 * fy + 1, rtol=1e-6)

    def test_bilinear_clamps_outside(self):
        grid = np.arange(16, dtype=np.float32).reshape(4, 4)
        self.assertEqual(float(mm.sample_bilinear(grid, np.array([-5.0]), np.array([-5.0]))[0]), 0.0)
        self.assertEqual(float(mm.sample_bilinear(grid, np.array([9.0]), np.array([9.0]))[0]), 15.0)

    def test_block_max_covers_every_point_of_its_block(self):
        rng = np.random.default_rng(2)
        heights = rng.normal(size=(17, 17)).astype(np.float32)
        grid = mm.block_max(heights, 4)
        self.assertEqual(grid.shape, (4, 4))
        for r in range(4):
            for c in range(4):
                block = heights[r * 4:r * 4 + 5, c * 4:c * 4 + 5]
                self.assertEqual(grid[r, c], block.max())
        # A peak on a shared edge counts for both blocks.
        heights[4, 2] = 100.0
        grid = mm.block_max(heights, 4)
        self.assertEqual((grid[0, 0], grid[1, 0]), (100.0, 100.0))

    def test_block_max_needs_whole_blocks(self):
        with self.assertRaises(ValueError):
            mm.block_max(np.zeros((10, 10), np.float32), 4)


class Picture(unittest.TestCase):
    def test_hillshade_faces_the_north_west_sun(self):
        cols = np.arange(32, dtype=np.float64)
        rising_east = np.tile(cols * 100.0, (32, 1))  # 1 m per pixel up towards the east
        flat = mm.hillshade(np.zeros((32, 32)), 1.0)
        np.testing.assert_allclose(flat, np.sin(np.radians(mm.SUN_ALTITUDE_DEG)), rtol=1e-9)
        west_facing = mm.hillshade(rising_east, 1.0)  # faces west, towards the sun
        east_facing = mm.hillshade(-rising_east, 1.0)
        self.assertGreater(west_facing[16, 16], flat[16, 16])
        self.assertLess(east_facing[16, 16], flat[16, 16])

    def test_lake_mask_fills_the_outline(self):
        terrain = synthetic_terrain()
        frame = mm.Frame.from_terrain(terrain)
        mask = mm.lake_mask(terrain["lakes"], frame, 100)
        # The lake spans 0.1..0.4 of the picture in both axes: 30 x 30 pixels (Pillow fills the
        # outline's own row and column of subpixels too, about 1.7% more).
        self.assertAlmostEqual(mask.sum(), 900.0, delta=20.0)
        self.assertEqual(mask[25, 25], 1.0)
        self.assertEqual(mask[75, 25], 0.0)  # south-west quarter: dry
        self.assertEqual(mask[25, 75], 0.0)  # north-east quarter: dry

    def test_render_draws_the_lake_where_it_is(self):
        terrain = synthetic_terrain()
        heights = np.full((65, 65), 5000.0, np.float32)
        rgb = mm.render(terrain, heights, size_px=100)
        self.assertEqual(rgb.shape, (100, 100, 3))
        self.assertEqual(tuple(rgb[25, 25]), mm.LAKE_FILL)
        self.assertNotEqual(tuple(rgb[75, 75]), mm.LAKE_FILL)

    def test_map_data(self):
        terrain = synthetic_terrain()
        heights = np.zeros((65, 65), np.float32)
        heights[10, 50] = 777.0
        old = mm.GRID_QUADS
        mm.GRID_QUADS = 16
        try:
            data = mm.map_data(terrain, heights)
        finally:
            mm.GRID_QUADS = old
        grid = data["height_grid"]
        self.assertEqual(grid["cells"], 4)
        self.assertEqual(grid["cell_cm"], 16 * 250.0)
        z = np.array(grid["max_z_cm"]).reshape(4, 4)
        self.assertEqual(z[0, 3], 777.0)  # row 10 is in block row 0, column 50 in block column 3
        self.assertEqual(z.sum(), 777.0)
        self.assertEqual(data["labels"][0]["text"], "South East Peak")
        self.assertEqual(data["world_min_cm"], [-8000.0, -8000.0])
        self.assertEqual(data["world_size_cm"], 16000.0)


@unittest.skipUnless((mm.GEN / "teton_height.r16").exists(), "needs the committed heightmap (git lfs pull)")
class CommittedData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.terrain = json.loads((mm.GEN / "teton_terrain.json").read_text(encoding="utf-8"))
        cls.heights = mm.load_heights_cm(cls.terrain)

    def test_heights_match_the_landmarks(self):
        frame = mm.Frame.from_terrain(self.terrain)
        quads = self.terrain["verts"] - 1
        for name, lm in self.terrain["landmarks"].items():
            u, v = frame.world_to_uv(lm["x_cm"], lm["y_cm"])
            z = float(mm.sample_bilinear(self.heights, np.array([u * quads]), np.array([v * quads]))[0])
            self.assertAlmostEqual(z, lm["ground_z_cm"], delta=1000.0, msg=name)  # within 10 m

    def test_height_grid_is_never_below_the_ground(self):
        grid = mm.block_max(self.heights, mm.GRID_QUADS)
        self.assertEqual(grid.shape, (127, 127))
        coarse = self.heights[::mm.GRID_QUADS, ::mm.GRID_QUADS]  # block corners
        self.assertTrue(np.all(grid >= coarse[:-1, :-1]))
        self.assertTrue(np.all(grid >= coarse[1:, 1:]))

    @unittest.skipUnless((mm.GEN / mm.OUT_PNG).exists(), "run make_map_image.py first")
    def test_committed_picture_shows_jenny_lake_as_water(self):
        from PIL import Image
        img = np.asarray(Image.open(mm.GEN / mm.OUT_PNG).convert("RGB"))
        frame = mm.Frame.from_terrain(self.terrain)
        jenny = np.asarray(self.terrain["lakes"][1]["outline_cm"])  # LAKE_NAMES[1] = JennyLake
        # A point well inside Jenny Lake: halfway from the east-shore landmark to the outline's centroid.
        shore = self.terrain["landmarks"]["JennyLakeEastShore"]
        cx, cy = jenny.mean(axis=0)
        x, y = (cx + shore["x_cm"]) / 2, (cy + shore["y_cm"]) / 2
        px, py = frame.world_to_px(x, y, img.shape[0])
        self.assertEqual(tuple(img[int(py), int(px)]), mm.LAKE_FILL)


if __name__ == "__main__":
    unittest.main()
