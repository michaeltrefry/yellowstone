#!/usr/bin/env python3
"""Unit tests for bake_impostors' grid, picture axes and copy rotations (the HLSL nodes use the
same math), the pixel stage's choice of pictures and the rule for a usable impostor:
python3 Tools/test_bake_impostors.py."""
import hashlib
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



def directions(steps=23):
    """View directions over the upper hemisphere (and a little below the horizon)."""
    for a in range(steps):
        az = 2 * math.pi * a / steps
        for e in range(-1, steps):
            el = math.radians(90.0 * e / (steps - 1))
            yield (math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el))


class PixelCells(unittest.TestCase):
    """pixel_cells, the Python port of the pixel stage's HLSL, picks a grid triangle whose
    weighted cells give back grid_position: the blend follows the view direction."""

    # The HLSL pixel_cells was ported from. If this fails, CELL_SELECT_HLSL changed: change
    # pixel_cells to match, check these tests, then update the hash.
    PORTED_HLSL_SHA1 = "f6c6d45c419cebb8b3e29d7f4146a109b3cef5e9"

    def test_the_port_matches_the_hlsl_it_was_written_from(self):
        self.assertEqual(hashlib.sha1(bi.CELL_SELECT_HLSL.encode()).hexdigest(), self.PORTED_HLSL_SHA1)
        self.assertIn(bi.CELL_SELECT_HLSL, bi.PS_HLSL)

    def test_weighted_cells_reconstruct_grid_position(self):
        for v in directions():
            cells, w = bi.pixel_cells(v)
            self.assertAlmostEqual(sum(w), 1.0)
            self.assertTrue(all(x >= -1e-9 for x in w), (v, w))
            for c in cells:
                self.assertTrue(all(0 <= k <= bi.FRAMES - 1 for k in c), (v, cells))
            vc = (v[0], v[1], max(v[2], 0.0))
            g = bi.grid_position(vc)
            got = tuple(sum(wi * c[k] for wi, c in zip(w, cells)) for k in (0, 1))
            self.assertTrue(close(got, g, 1e-9), (v, got, g))

    def test_a_picture_direction_uses_that_picture_alone(self):
        for i in range(bi.FRAMES):
            for j in range(bi.FRAMES):
                cells, w = bi.pixel_cells(bi.frame_direction(i, j))
                weight = sum(wi for wi, c in zip(w, cells) if close(c, (i, j), 1e-9))
                self.assertAlmostEqual(weight, 1.0, places=6, msg=(i, j, cells, w))


class UsableImpostor(unittest.TestCase):
    """impostor_problem: an impostor draws only with its own instance and atlases."""

    P = bi.impostor_paths("/Game/X/Mesh/SM_Tree")
    OK = dict(quad_exists=True, mi_exists=True, slot0=P["material"], atlases=(P["color"], P["normal"]))

    def problem(self, **change):
        return bi.impostor_problem(self.P, **{**self.OK, **change})

    def test_a_complete_impostor_is_usable(self):
        self.assertIsNone(self.problem())

    def test_never_baked(self):
        self.assertEqual(self.problem(quad_exists=False, mi_exists=False), bi.MISSING)

    def test_partial_bakes_are_not_usable(self):
        cases = {"no instance": dict(mi_exists=False), "no quad": dict(quad_exists=False),
                 "quad on the parent material": dict(slot0=bi.MATERIAL),
                 "quad without a material": dict(slot0=None),
                 "placeholder atlas": dict(atlases=("/Engine/EngineResources/Black", self.P["normal"])),
                 "missing normal atlas": dict(atlases=(self.P["color"], None))}
        for name, change in cases.items():
            with self.subTest(name):
                problem = self.problem(**change)
                self.assertIsNotNone(problem)
                self.assertNotEqual(problem, bi.MISSING)


class MaterialHash(unittest.TestCase):
    def test_hash_is_stable_and_follows_the_hlsl(self):
        self.assertEqual(bi.material_hash(), bi.material_hash())
        before = bi.material_hash()
        old = bi.PS_HLSL
        try:
            bi.PS_HLSL = old + "\n// changed"
            self.assertNotEqual(bi.material_hash(), before)
        finally:
            bi.PS_HLSL = old


if __name__ == "__main__":
    unittest.main()
