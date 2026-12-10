#!/usr/bin/env python3
"""Unit tests for prepare_distant.py: Tools/.venv/bin/python -I Tools/test_prepare_distant.py
(needs numpy, scipy, tifffile, Pillow, scikit-image: the Tools/.venv of docs/HANDOFF.md).

The tests on the committed SourceData/generated files need no raw download; the one on the
raw raster is skipped without it."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prepare_distant as pd  # noqa: E402
from prepare_terrain import latlon_to_local  # noqa: E402


class Encoding(unittest.TestCase):
    def test_round_trip_within_half_a_step(self):
        h = np.array([1431.55, 2000.0, 4163.88, 3333.333])
        back = pd.decode_heights(pd.encode_heights(h))
        self.assertLessEqual(np.abs(back - h).max(), pd.HEIGHT_STEP_M / 2 + 1e-9)

    def test_out_of_range_heights_fail(self):
        with self.assertRaises(RuntimeError):
            pd.encode_heights(np.array([900.0]))
        with self.assertRaises(RuntimeError):
            pd.encode_heights(np.array([pd.HEIGHT_BASE_M + 70000 * pd.HEIGHT_STEP_M]))


class Projection(unittest.TestCase):
    def test_local_to_lonlat_inverts_prepare_terrain(self):
        for lat, lon in ((43.8, -110.73), (44.9, -109.6), (42.6, -111.9), (43.7410, -110.8022)):
            x, y = latlon_to_local(lat, lon)
            lon2, lat2 = pd.local_to_lonlat(x, y)
            self.assertAlmostEqual(float(lon2), lon, places=9)
            self.assertAlmostEqual(float(lat2), lat, places=9)


class Lakes(unittest.TestCase):
    def test_flat_areas_of_enough_cells_are_lakes(self):
        rng = np.random.default_rng(1)
        data = 2000.0 + rng.normal(0.0, 3.0, (60, 60))
        data[10:20, 10:20] = 2050.0        # 100 cells: a lake
        data[40:43, 40:43] = 2010.0        # 9 cells: too small
        mask = pd.lake_mask(data)
        self.assertTrue(mask[12:18, 12:18].all())
        self.assertFalse(mask[40:43, 40:43].any())
        self.assertEqual(int(mask.sum()), int(((mask[5:25, 5:25]).sum())))


class Generated(unittest.TestCase):
    """The committed grids."""

    @classmethod
    def setUpClass(cls):
        cls.meta, cls.levels = pd.load_levels()

    def test_levels_as_configured(self):
        self.assertEqual([(c, n) for c, n, _, _ in self.levels], [tuple(lv) for lv in pd.LEVELS])
        for cell, n, h, w in self.levels:
            self.assertEqual(h.shape, (n, n))
            self.assertTrue(np.isfinite(h).all())
            self.assertGreater(h.min(), 1400.0)
            self.assertLess(h.max(), 4200.0)
            self.assertTrue(((w >= 0) & (w <= 1)).all())

    def test_finest_level_matches_the_playable_map(self):
        """Wrongly placed grids (one cell off, or the sidecar's requested box) fail this."""
        cell, n, h, _ = self.levels[0]
        x, y, elev = pd.playable_heights(step=40)
        keep = (np.abs(x) < 9500) & (np.abs(y) < 9500)
        c0 = (n - 1) / 2
        col = x[keep] / cell + c0
        row = y[keep] / cell + c0
        from scipy import ndimage
        d = np.abs(ndimage.map_coordinates(h, [row, col], order=1) - elev[keep])
        self.assertLess(float(np.median(d)), pd.CHECK_MEDIAN_M)
        self.assertLess(float(np.percentile(d, 95)), pd.CHECK_P95_M)

    def test_jackson_lake_is_water_north_of_the_map(self):
        """Jackson Lake runs on north of the playable map (around 43.93 N, 110.68 W)."""
        cell, n, h, w = self.levels[0]
        x, y = latlon_to_local(43.93, -110.68)
        r, c = int(round(y / cell + (n - 1) / 2)), int(round(x / cell + (n - 1) / 2))
        self.assertGreater(w[r, c], 0.9)
        self.assertAlmostEqual(h[r, c], 2055.4, delta=1.5)

    def test_extent_is_the_rasters_own(self):
        lon0, lat0, lon1, lat1 = self.meta["source_extent_lon_lat"]
        self.assertAlmostEqual((lat0 + lat1) / 2, pd.CENTER_LAT, places=3)
        self.assertAlmostEqual((lon0 + lon1) / 2, pd.CENTER_LON, places=3)


@unittest.skipUnless(pd.RAW.exists(), "raw download not present")
class Raw(unittest.TestCase):
    def test_extent_comes_from_the_geotiff_tags(self):
        data, lon0, lat0, dlon, dlat = pd.read_raster()
        self.assertEqual(data.shape, (2000, 2000))
        # Square cells in degrees: the server widened the requested box north and south.
        self.assertAlmostEqual(dlon, dlat, places=9)
        self.assertAlmostEqual(lat0, 45.04262, places=4)


if __name__ == "__main__":
    unittest.main()
