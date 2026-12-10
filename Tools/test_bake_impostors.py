#!/usr/bin/env python3
"""Unit tests for bake_impostors' grid, picture axes and copy rotations (the HLSL nodes use the
same math): python3 Tools/test_bake_impostors.py."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bake_impostors as bi  # noqa: E402


def close(a, b, eps=1e-6):
    return all(abs(x - y) < eps for x, y in zip(a, b))


class Grid(unittest.TestCase):
    def test_corners_are_on_the_horizon_and_the_middle_looks_down(self):
        n = bi.FRAMES
        for i, j in ((0, 0), (0, n - 1), (n - 1, 0), (n - 1, n - 1)):
            self.assertAlmostEqual(bi.frame_direction(i, j)[2], 0.0)
        # FRAMES is even: the four middle pictures are the nearest to straight down.
        m = n // 2
        self.assertGreater(bi.frame_direction(m, m)[2], 0.9)

    def test_grid_position_inverts_frame_direction(self):
        for i in range(bi.FRAMES):
            for j in range(bi.FRAMES):
                g = bi.grid_position(bi.frame_direction(i, j))
                self.assertTrue(close(g, (i, j), 1e-9), (i, j, g))

    def test_every_upper_direction_falls_inside_the_grid(self):
        for k in range(200):
            az, el = k * 0.731, (k % 20) / 19 * math.pi / 2
            d = (math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el))
            gx, gy = bi.grid_position(d)
            self.assertTrue(-1e-9 <= gx <= bi.FRAMES - 1 + 1e-9 and -1e-9 <= gy <= bi.FRAMES - 1 + 1e-9)


class Axes(unittest.TestCase):
    def test_picture_axes_are_orthonormal_with_up_upwards(self):
        for i in range(bi.FRAMES):
            for j in range(bi.FRAMES):
                d = bi.frame_direction(i, j)
                right, up = bi.frame_axes(d)
                for a, b in ((d, right), (d, up), (right, up)):
                    self.assertAlmostEqual(bi.dot(a, b), 0.0)
                self.assertAlmostEqual(bi.dot(right, right), 1.0)
                self.assertGreaterEqual(up[2], 0.0)

    def test_straight_down_has_a_fixed_up(self):
        right, up = bi.frame_axes((0.0, 0.0, 1.0))
        self.assertTrue(close(up, (-1.0, 0.0, 0.0)))

    def test_copy_rotation_turns_the_view_direction_to_the_capture(self):
        # The capture looks along +X with +Y right and +Z up: the copy's view direction must end
        # up at -X (towards the capture), its right at +Y and its up at +Z.
        for i, j in ((0, 0), (3, 7), (6, 6), (11, 2)):
            d = bi.frame_direction(i, j)
            right, up = bi.frame_axes(d)
            qx, qy, qz = bi.copy_rotation_axes(d)

            def rot(v):
                return tuple(v[0] * qx[k] + v[1] * qy[k] + v[2] * qz[k] for k in range(3))

            self.assertTrue(close(rot(d), (-1.0, 0.0, 0.0)))
            self.assertTrue(close(rot(right), (0.0, 1.0, 0.0)))
            self.assertTrue(close(rot(up), (0.0, 0.0, 1.0)))
            # A proper rotation (no mirror): determinant +1.
            self.assertAlmostEqual(bi.dot(qx, bi.cross(qy, qz)), 1.0)


class Layout(unittest.TestCase):
    def test_cells_tile_the_capture(self):
        cell = 100.0
        ys = sorted({bi.cell_centre(i, 0, cell)[0] for i in range(bi.FRAMES)})
        zs = sorted({bi.cell_centre(0, j, cell)[1] for j in range(bi.FRAMES)})
        half = bi.FRAMES * cell / 2
        self.assertAlmostEqual(ys[0] - cell / 2, -half)
        self.assertAlmostEqual(ys[-1] + cell / 2, half)
        self.assertAlmostEqual(zs[0] - cell / 2, -half)
        # Row 0 is at the top of the picture.
        self.assertGreater(bi.cell_centre(0, 0, cell)[1], bi.cell_centre(0, 1, cell)[1])

    def test_tree_box_holds_the_tree_from_every_side(self):
        centre, a, c, radius, cell = bi.tree_box((-146, -177, -103), (204, 146, 1704))
        self.assertTrue(close(centre, (29.0, -15.5, 800.5)))
        self.assertAlmostEqual(c, 903.5)
        self.assertGreaterEqual(a, 175.0)
        self.assertGreater(cell, 2 * radius)

    def test_impostor_paths_stay_in_the_ignored_folder(self):
        p = bi.impostor_paths("/Game/Pinus_Contorta/Mesh/SM_Pinus_contorta_G_HD")
        for k in ("mesh", "material", "color", "normal"):
            self.assertTrue(p[k].startswith(bi.IMPOSTOR_ROOT + "/SM_Pinus_contorta_G_HD/"), p[k])
        self.assertEqual(p["mesh"], bi.IMPOSTOR_ROOT + "/SM_Pinus_contorta_G_HD/SM_Pinus_contorta_G_HD_Impostor")
        self.assertFalse(bi.MATERIAL.startswith(bi.IMPOSTOR_ROOT))


if __name__ == "__main__":
    unittest.main()
