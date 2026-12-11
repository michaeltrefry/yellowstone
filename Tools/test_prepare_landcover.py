#!/usr/bin/env python3
"""Unit tests for the land cover around the map (WILD-24): Tools/prepare_landcover.py and the
committed grids it wrote, and their readers in distant_grids.py.
Run: Tools/.venv/bin/python -I Tools/test_prepare_landcover.py (numpy and Pillow; no raw data
needed: the classification test uses a small made-up attribute table)."""
import json
import os
import sys
import unittest

import numpy as np
from PIL import Image

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
import distant_grids  # noqa: E402
import prepare_landcover as pl  # noqa: E402
import prepare_vegetation as pv  # noqa: E402

GEN = pl.GEN


def row(name, phys="", lf="", sb=""):
    return {"EVT_NAME": name, "EVT_PHYS": phys, "EVT_LF": lf, "EVT_SBCLS": sb, "EVT_GP_N": "", "EVT_ORDER": "",
            "EVT_CLASS": "", "EVT_SUBCLS": ""}


class Classify(unittest.TestCase):
    def test_quarries_and_developed_take_the_land_around_them(self):
        table = {
            7011: row("Rocky Mountain Subalpine Dry-Mesic Spruce-Fir Forest and Woodland", "Conifer", "Tree"),
            7295: row("Quarries-Strip Mines-Gravel Pits-Well and Wind Pads", "Quarries-Strip Mines-Gravel Pits-Well and Wind Pads"),
        }
        lut = pv.classify_codes(table, [7011, 7295])
        self.assertEqual(lut[7295][0], pv.FILL)
        evt = np.full((9, 9), 7011, np.int32)
        evt[4, 4] = 7295
        classes, _, filled = pl.classify(evt, table)
        self.assertEqual(filled, 1)
        self.assertEqual(classes[4, 4], classes[0, 0])
        self.assertNotEqual(classes[0, 0], 0)


class Helpers(unittest.TestCase):
    def test_band_frame_extends_the_playable_grid_evenly(self):
        n, origin = pl.band_frame(10160.0)
        self.assertEqual(n, 2540)
        self.assertEqual(origin, -12700.0)
        self.assertEqual((n - 2032) % 2, 0)

    def test_smoothing_keeps_a_uniform_area_and_rounds_a_corner(self):
        a = np.ones((40, 40), np.uint8)
        a[:20, :20] = 2
        out = pl.smooth_classes(a, 2.5)
        self.assertEqual(out[0, 0], 2)
        self.assertEqual(out[39, 39], 1)
        self.assertEqual(out[19, 19], 1)  # the corner of the square is rounded off
        self.assertEqual(set(np.unique(out)), {1, 2})

    def test_value_noise_is_smooth_and_in_range(self):
        x = np.linspace(0, 300, 3001)
        v = pl.value_noise(x, np.zeros_like(x), 30.0, 1)
        self.assertGreaterEqual(v.min(), 0.0)
        self.assertLessEqual(v.max(), 1.0)
        self.assertLess(np.abs(np.diff(v)).max(), 0.02)


class Generated(unittest.TestCase):
    """The committed grids (SourceData/generated)."""

    @classmethod
    def setUpClass(cls):
        cls.meta, cls.ring, cls.band = distant_grids.load_landcover(GEN)
        cls.playable = np.asarray(Image.open(GEN / "teton_vegetation.png"))

    def test_ring_frame_matches_the_height_levels(self):
        cell, n, ring = self.ring
        _, levels = distant_grids.load_levels(GEN)
        # Centred like them (odd sample count, the centre sample on the map centre), at the
        # finest level's spacing, out as far as the coarsest reaches.
        self.assertEqual(cell, levels[0][0])
        self.assertEqual(n % 2, 1)
        self.assertEqual(ring.shape, (n, n))
        self.assertGreaterEqual((n - 1) / 2 * cell, max((ln - 1) / 2 * lc for lc, ln, _, _ in levels))

    def test_band_copies_the_playable_class_map_inside(self):
        cell, origin, band = self.band
        inner = self.playable.shape[0]
        pad = (band.shape[0] - inner) // 2
        self.assertEqual(cell, 10.0)
        self.assertAlmostEqual(origin + pad * cell, -inner * cell / 2.0)
        np.testing.assert_array_equal(band[pad:pad + inner, pad:pad + inner], self.playable)

    def test_only_known_classes_and_no_nodata(self):
        n_classes = len(pv.CLASSES)
        for grid in (self.ring[2], self.band[2]):
            self.assertGreater(grid.min(), 0)
            self.assertLess(grid.max(), n_classes)

    def test_classes_run_on_across_the_edge(self):
        _, _, band = self.band
        inner = self.playable.shape[0]
        pad = (band.shape[0] - inner) // 2
        for side, v in pl.edge_continuity(band, pad, inner).items():
            with self.subTest(side=side):
                # As alike as the playable map's own neighbouring cells, or more.
                self.assertGreaterEqual(v["past_vs_edge"], v["edge_vs_inside"])
                self.assertGreater(v["past_vs_edge"], 0.95)

    def test_ring_agrees_with_the_playable_map_where_both_exist(self):
        cell, n, ring = self.ring
        inner = self.playable.shape[0]
        # Ring samples inside the playable square against the 10 m cell they fall in.
        c = (np.arange(n) - (n - 1) / 2) * cell
        idx = np.nonzero(np.abs(c) < inner * 5.0 - 1.0)[0]
        cells = np.floor((c[idx] + inner * 5.0) / 10.0).astype(int)
        got = ring[np.ix_(idx, idx)]
        want = self.playable[np.ix_(cells, cells)]
        self.assertGreater(float((got == want).mean()), 0.7)

    def test_metadata_records_its_checks(self):
        meta = json.loads((GEN / "teton_distant_landcover.json").read_text(encoding="utf-8"))
        self.assertGreater(meta["checks"]["playable_agreement_90m"], 0.75)
        self.assertEqual(set(meta["checks"]["edge_continuity"]), {"north", "south", "west", "east"})
        self.assertAlmostEqual(sum(meta["ring"]["class_percent"].values()), 100.0, places=1)


if __name__ == "__main__":
    unittest.main()
