"""Turn the USGS 3DEP 100 m elevation download around the map into the distant terrain's
height grids (WILD-18).

The playable map is 20.32 km square. Around it, out to about 100 km, the game draws a
static mesh of the real terrain (Tools/distant_mesh.py builds it from these grids), so
from the peaks the land runs on to the horizon.

Input (SourceData/raw/distant/, git-ignored, public domain):
  usgs_3dep_200km_100m.tif   2000 x 2000 float32 heights in metres, NAD83 geographic,
                             from the 3DEP elevation ImageServer (exportImage).
  usgs_3dep_200km_100m.json  the request and its download date.

The raster's own GeoTIFF tags give its extent; the sidecar's bbox is only what was
asked for. The server keeps pixels square in degrees, so it widened the box north and
south: the raster covers 42.557-45.043 N (about 276 km) by 111.973-109.487 W (200 km),
with cells about 100 m east-west and 138 m north-south. The script checks this against
the playable heightmap (see check_against_playable).

Outputs (SourceData/generated/, committed through LFS):
  teton_distant.json            the levels below, the height encoding, the source and the check
  teton_distant_<cell>m.png     16-bit greyscale heights: value = (elevation - HEIGHT_BASE_M) / HEIGHT_STEP_M
  teton_distant_<cell>m_water.png  8-bit share of each cell that is a lake (0..255)

Each level is a square grid in prepare_terrain.py's projection (metres east and south of
the map centre, the same metres_per_degree), centred on the map, sample (row, col) at
x = (col - (n - 1) / 2) * cell, y = (row - (n - 1) / 2) * cell (row 0 north). Finer levels
cover less ground: LEVELS below. Coarser levels are low-pass filtered before sampling.

Lakes: the DEM is hydro-flattened, so every lake is an exactly flat area (the same rule as
prepare_terrain.find_lakes). Flat areas of at least MIN_LAKE_PX source cells count.

Run:  Tools/.venv/bin/python -I Tools/prepare_distant.py   (about 10 s)
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_terrain import CENTER_LAT, CENTER_LON, M_LAT, M_LON  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "SourceData/raw/distant/usgs_3dep_200km_100m.tif"
SIDECAR = RAW.with_suffix(".json")
GEN = ROOT / "SourceData/generated"
OUT_JSON = GEN / "teton_distant.json"

# (cell m, samples per side). Half-widths 25.6, 51.2 and 99.6 km; the raster ends about
# 99.9 km east and west of the centre, and the bicubic needs a cell beyond the last sample.
LEVELS = ((100.0, 513), (200.0, 513), (400.0, 499))
HEIGHT_BASE_M = 1000.0
HEIGHT_STEP_M = 0.05
# Flat areas of at least this many source cells (about 1.4 ha each) are lakes.
MIN_LAKE_PX = 20
FLAT_GRADIENT_M = 1e-3
# The check against the playable map: median and 95th percentile of |difference| over the
# map, at 100 m cells. As placed: 3.9 and 35.9 m; shifted one cell east 11.4 and 78.7 m, one
# cell south 15.5 and 110 m; with the sidecar's requested box as the extent 40 and 639 m.
CHECK_MEDIAN_M = 6.0
CHECK_P95_M = 50.0


def level_name(cell_m: float) -> str:
    return f"teton_distant_{int(cell_m)}m"


def read_raster(path: Path = RAW):
    """(heights, lon0, lat0, dlon, dlat): row 0 north; (lon0, lat0) is the north-west
    corner of the north-west cell (pixel is area)."""
    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        geo = tif.geotiff_metadata or {}
        scale = page.tags["ModelPixelScaleTag"].value
        tie = page.tags["ModelTiepointTag"].value
        data = page.asarray().astype(np.float32)
    if geo.get("GeographicTypeGeoKey") is not None and int(geo["GeographicTypeGeoKey"]) != 4269:
        raise RuntimeError(f"{path.name}: expected NAD83 geographic (EPSG:4269), got {geo['GeographicTypeGeoKey']}")
    if geo.get("GTRasterTypeGeoKey") is not None and int(geo["GTRasterTypeGeoKey"]) != 1:
        raise RuntimeError(f"{path.name}: expected pixel-is-area")
    if not np.isfinite(data).all() or data.min() < -1000:
        raise RuntimeError(f"{path.name} holds no-data values")
    lon0 = tie[3] - tie[0] * scale[0]
    lat0 = tie[4] + tie[1] * scale[1]
    return data, lon0, lat0, float(scale[0]), float(scale[1])


def local_to_lonlat(x_m, y_m):
    """Inverse of prepare_terrain.latlon_to_local: metres east / south of the centre."""
    return CENTER_LON + np.asarray(x_m) / M_LON, CENTER_LAT - np.asarray(y_m) / M_LAT


def lake_mask(data):
    """Hydro-flattened lakes: flat areas of at least MIN_LAKE_PX cells."""
    gy, gx = np.gradient(data.astype(np.float64))
    flat = (np.abs(gx) < FLAT_GRADIENT_M) & (np.abs(gy) < FLAT_GRADIENT_M)
    labels, n = ndimage.label(flat)
    if n == 0:
        return np.zeros(data.shape, bool)
    sizes = ndimage.sum(flat, labels, np.arange(1, n + 1))
    keep = np.zeros(n + 1, bool)
    keep[1:] = sizes >= MIN_LAKE_PX
    return keep[labels]


def sample(grid, lon0, lat0, dlon, dlat, x_m, y_m, order=3):
    """grid (row 0 north) at local points, bicubic (order 3) or bilinear (1)."""
    lon, lat = local_to_lonlat(x_m, y_m)
    cols = (lon - lon0) / dlon - 0.5
    rows = (lat0 - lat) / dlat - 0.5
    if cols.min() < 1 or rows.min() < 1 or cols.max() > grid.shape[1] - 2 or rows.max() > grid.shape[0] - 2:
        raise RuntimeError("a sample lies outside the raster")
    return ndimage.map_coordinates(grid, [rows, cols], order=order, mode="nearest")


def level_coords(cell_m: float, n: int):
    half = (n - 1) / 2 * cell_m
    xs = np.linspace(-half, half, n)
    return np.meshgrid(xs, xs)  # x east (columns), y south (rows)


def build_levels(data, lon0, lat0, dlon, dlat):
    """[(cell, heights float32 (n, n), water float32 (n, n))] for LEVELS."""
    lakes = lake_mask(data).astype(np.float32)
    src_cell_m = min(dlon * M_LON, dlat * M_LAT)
    out = []
    for cell, n in LEVELS:
        x, y = level_coords(cell, n)
        factor = cell / src_cell_m
        if factor > 1.5:
            # Low-pass before sampling a coarser grid, so ridges don't alias.
            sigma = 0.4 * factor
            sigmas = (sigma * src_cell_m / (dlat * M_LAT), sigma * src_cell_m / (dlon * M_LON))
            h_src = ndimage.gaussian_filter(data, sigmas)
            w_src = ndimage.gaussian_filter(lakes, sigmas)
        else:
            h_src, w_src = data, lakes
        h = sample(h_src, lon0, lat0, dlon, dlat, x, y, order=3).astype(np.float32)
        w = np.clip(sample(w_src, lon0, lat0, dlon, dlat, x, y, order=1), 0.0, 1.0).astype(np.float32)
        out.append((cell, h, w))
    return out


def encode_heights(h):
    v = np.round((np.asarray(h, np.float64) - HEIGHT_BASE_M) / HEIGHT_STEP_M)
    if v.min() < 0 or v.max() > 65535:
        raise RuntimeError(f"heights {np.min(h):.1f}..{np.max(h):.1f} m do not fit the 16-bit encoding")
    return v.astype(np.uint16)


def decode_heights(v):
    return HEIGHT_BASE_M + np.asarray(v, np.float64) * HEIGHT_STEP_M


def load_levels(gen: Path = GEN):
    """[(cell, n, heights float64 m (n, n), water 0..1 (n, n))] from the generated files."""
    meta = json.loads((gen / "teton_distant.json").read_text(encoding="utf-8"))
    out = []
    for lv in meta["levels"]:
        h = np.asarray(Image.open(gen / lv["heights"]), dtype=np.uint16)
        w = np.asarray(Image.open(gen / lv["water"]), dtype=np.float64) / 255.0
        if h.shape != (lv["n"], lv["n"]) or w.shape != h.shape:
            raise RuntimeError(f"{lv['heights']}: expected {lv['n']} x {lv['n']} samples, got {h.shape}")
        out.append((float(lv["cell_m"]), int(lv["n"]),
                    meta["height_base_m"] + h.astype(np.float64) * meta["height_step_m"], w))
    return meta, out


def playable_heights(step: int = 40, gen: Path = GEN):
    """The playable heightmap every step vertices (40 = 100 m): (x_m, y_m, elevation)."""
    terrain = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
    n = terrain["verts"]
    raw = np.memmap(gen / terrain["heightmap"], dtype="<u2", mode="r", shape=(n, n))
    idx = np.arange(0, n, step)
    v = np.asarray(raw[np.ix_(idx, idx)], np.float64)
    elev = terrain["zmin_m"] + v / 65535.0 * (terrain["zmax_m"] - terrain["zmin_m"])
    coord = idx * terrain["quad_m"] - terrain["size_m"] / 2
    x, y = np.meshgrid(coord, coord)
    return x, y, elev


def check_against_playable(data, lon0, lat0, dlon, dlat):
    """Median and 95th percentile of |distant - playable| over the playable map (m), and the
    offset (cells east, south) within +-2 cells that fits best. A wrong extent shows here."""
    x, y, elev = playable_heights()
    keep = (np.abs(x) < 9500) & (np.abs(y) < 9500)  # off the lakes' carved edges
    x, y, elev = x[keep], y[keep], elev[keep]
    best = None
    for dx in (-2, -1, 0, 1, 2):
        for dy in (-2, -1, 0, 1, 2):
            d = sample(data, lon0, lat0, dlon, dlat, x + dx * dlon * M_LON, y + dy * dlat * M_LAT) - elev
            med = float(np.median(np.abs(d)))
            if best is None or med < best[0]:
                best = (med, dx, dy)
    d = np.abs(sample(data, lon0, lat0, dlon, dlat, x, y) - elev)
    return {"median_abs_m": round(float(np.median(d)), 2), "p95_abs_m": round(float(np.percentile(d, 95)), 2),
            "best_offset_cells": [best[1], best[2]]}


def main():
    data, lon0, lat0, dlon, dlat = read_raster()
    side = json.loads(SIDECAR.read_text(encoding="utf-8"))
    if list(side["size_px"]) != [data.shape[1], data.shape[0]]:
        raise RuntimeError(f"{RAW.name}: size {data.shape} does not match the sidecar's {side['size_px']}")
    extent = [lon0, lat0 - data.shape[0] * dlat, lon0 + data.shape[1] * dlon, lat0]
    print(f"raster {data.shape}, {data.min():.1f}..{data.max():.1f} m, extent lon/lat "
          f"{extent[0]:.5f}, {extent[1]:.5f}, {extent[2]:.5f}, {extent[3]:.5f} (requested {side['bbox_lon_lat']})")

    check = check_against_playable(data, lon0, lat0, dlon, dlat)
    print(f"against the playable map: median |diff| {check['median_abs_m']} m, "
          f"95% {check['p95_abs_m']} m, best offset {check['best_offset_cells']} cells")
    if check["median_abs_m"] > CHECK_MEDIAN_M or check["p95_abs_m"] > CHECK_P95_M or check["best_offset_cells"] != [0, 0]:
        raise RuntimeError("the raster does not line up with the playable heightmap; check its extent")

    GEN.mkdir(parents=True, exist_ok=True)
    levels = []
    for cell, h, w in build_levels(data, lon0, lat0, dlon, dlat):
        name = level_name(cell)
        Image.fromarray(encode_heights(h)).save(GEN / f"{name}.png")
        Image.fromarray(np.round(w * 255).astype(np.uint8)).save(GEN / f"{name}_water.png")
        n = h.shape[0]
        levels.append({"cell_m": cell, "n": n, "half_m": (n - 1) / 2 * cell,
                       "heights": f"{name}.png", "water": f"{name}_water.png",
                       "min_m": round(float(h.min()), 2), "max_m": round(float(h.max()), 2),
                       "water_share": round(float(w.mean()), 4)})
        print(f"{name}: {n} x {n}, {h.min():.1f}..{h.max():.1f} m, water {w.mean() * 100:.2f}%")
    meta = {
        "source": RAW.name,
        "source_url": side.get("url"),
        "source_extent_lon_lat": [round(v, 6) for v in extent],
        "source_cell_deg": [dlon, dlat],
        "requested_bbox_lon_lat": side.get("bbox_lon_lat"),
        "center_lat": CENTER_LAT, "center_lon": CENTER_LON,
        "projection": "prepare_terrain.latlon_to_local: x = (lon - center_lon) * m_lon, y = (center_lat - lat) * m_lat",
        "height_base_m": HEIGHT_BASE_M, "height_step_m": HEIGHT_STEP_M,
        "check_against_playable": check,
        "levels": levels,
    }
    OUT_JSON.write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT_JSON}")


if __name__ == "__main__":
    main()
