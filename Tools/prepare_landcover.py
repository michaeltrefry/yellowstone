"""Land cover beyond the playable map (WILD-24): the LANDFIRE 2025 vegetation type map at
90 m around the map -> class grids for the distant terrain, in the same nine classes as the
playable map's class map (Tools/prepare_vegetation.py: same attribute table, same
CLASS_RULES, same fill of developed cells from their neighbours, same projection).

Source (public domain, already downloaded, git-ignored):
  SourceData/raw/distant/LF2025_EVT_90m_<box>.tif + .json  LF2025_EVT_CONUS, EPSG:5070, 90 m
      cells (nearest neighbour from the native 30 m grid), a 200 km square around the map
  SourceData/raw/landfire_evt_table/LF2025_EVT.csv          the attribute table
The raster is checked like prepare_vegetation's (GeoTIFF tags: EPSG:5070, 90 m cells, the
requested corner and size); the script stops and names the file if it does not match.

Outputs (SourceData/generated/, committed; Tools/distant_mesh.py and nature_placement.py
read them, so a rebuild needs no raw download):

  teton_distant_landcover.png       1993 x 1993, 8-bit palette, pixel = class id. Sample
      (row, col) at x = (col - 996) * 100 m, y = (row - 996) * 100 m (metres east and south
      of the map centre, prepare_terrain's projection), like the distant height grids
      (Tools/distant_grids.py): the whole distant ring out to 99.6 km. Each sample takes the
      90 m cell it falls in. The distant mesh's colours come from it.
  teton_distant_landcover_band.png  2540 x 2540, 8-bit palette: 10 m cells over the playable
      map and BAND_M around it, on the playable class grid (cell edges at -10160 + k * 10 m,
      extended by 254 cells on every side; row 0 north, col 0 west). Inside the playable
      square it is teton_vegetation.png, cell for cell. Outside it the 90 m classes with
      their stair-step edges rounded (each class's share blurred over SMOOTH_M, then the
      largest share), and within EDGE_BLEND_M of the edge the playable map's own edge cells
      carried outward, thinning out in noisy patches, so the classes run on across the
      edge without a line. Trees, rocks and ground cover past the edge are placed from it.
  teton_distant_landcover.json      legend, grid frames, source, class shares, and checks:
      how often the 90 m classes agree with the playable map's 10 m classes at the same
      points, and how the band's first cells past the edge agree with the edge cells.
  teton_distant_landcover_preview.png  the ring's classes (1993 px, halved), the playable
      square outlined.

Run:  Tools/.venv/bin/python -I Tools/prepare_landcover.py   (numpy and Pillow; about 10 s)
Rerun after prepare_vegetation.py (the band copies its class map).
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prepare_vegetation as pv  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "SourceData/generated"
RAW_DIR = ROOT / "SourceData/raw/distant"
RAW_NAME = "LF2025_EVT_90m_-1291035_2289075_-1063155_2518305"
SRC_CELL_M = 90.0

# The ring grid: the distant height grids' frame (distant_grids.py), 100 m samples to 99.6 km.
RING_CELL_M = 100.0
RING_N = 1993
# The band grid: BAND_M of 10 m cells on every side of the playable map: two nature cells
# (Tools/build_nature.CELL_M, 1270 m), one HLOD cell, so the band's cells stream and merge
# like the map's own.
BAND_M = 2540.0
CELL_M = 10.0
# Outside the playable map the 90 m classes are rounded: each class's share blurred with this
# sigma (m), then the largest share wins (no 90 m stairs, no lone cells).
SMOOTH_M = 25.0
# Within this distance (m) past the edge, a cell takes the class of the nearest playable edge
# cell with a probability falling from 1 at the edge to 0 here, picked by noise NOISE_M across,
# so the classes cross the edge without a line.
EDGE_BLEND_M = 80.0
NOISE_M = 30.0
SEED = 24

NAMES = [name for _, name, _ in pv.CLASSES]
PALETTE = [v for _, _, c in pv.CLASSES for v in c]


def raw_paths(raw_dir: Path = RAW_DIR):
    return raw_dir / f"{RAW_NAME}.tif", raw_dir / f"{RAW_NAME}.json"


def load_source(raw_dir: Path = RAW_DIR):
    """(classes per 90 m cell after the developed fill, x0, y0, cell, request) of the raw clip."""
    tif, side = raw_paths(raw_dir)
    req = json.loads(side.read_text(encoding="utf-8"))
    box = tuple(float(v) for v in req["box_5070"])
    width, height = (int(v) for v in req["size"])
    evt, x0, y0, sx, sy = pv.load_raster(tif, box, (height, width), cell_m=SRC_CELL_M)
    table = pv.get_table()
    classes, lut, filled = classify(evt, table)
    return classes, x0, y0, sx, req, lut, filled


def fill_window_cells():
    """prepare_vegetation's fill window (FILL_WINDOW cells of 30 m) in this clip's cells: the
    odd count nearest the same width, at least 3 (the smallest square around a cell)."""
    width_m = pv.FILL_WINDOW * pv.SRC_CELL_M
    return max(3, 2 * int(round((width_m / SRC_CELL_M - 1) / 2)) + 1)


def classify(evt, table):
    """Class id per cell by prepare_vegetation's rules, developed cells filled from the land
    around them. Returns (classes uint8, {code: (class, rule, proxy)}, filled cell count)."""
    codes = np.unique(evt)
    lut = pv.classify_codes(table, codes)
    lo = int(codes.min())
    code_to_class = np.zeros(int(codes.max()) - lo + 1, np.uint8)
    for code in codes:
        cls = lut[int(code)][0]
        code_to_class[int(code) - lo] = pv.FILL_ID if cls == pv.FILL else pv.CLASS_ID[cls]
    classes, filled = pv.fill_from_neighbours(code_to_class[evt.astype(np.int64) - lo], fill_window_cells())
    if (classes == 0).any():
        raise RuntimeError(f"{int((classes == 0).sum())} cells of the 90 m clip have no data")
    return classes, lut, filled


class Frame:
    """prepare_terrain's local projection (metres east and south of the map centre)."""

    def __init__(self, meta):
        self.center_lat = meta["center_lat"]
        self.center_lon = meta["center_lon"]
        self.half = meta["size_m"] / 2.0
        self.m_lat, self.m_lon = pv.metres_per_degree(self.center_lat)

    def to_5070(self, x_m, y_m):
        lat = self.center_lat - np.asarray(y_m, np.float64) / self.m_lat
        lon = self.center_lon + np.asarray(x_m, np.float64) / self.m_lon
        return pv.albers_forward(lat, lon)


def sample(classes, x0, y0, cell, frame: Frame, x_m, y_m):
    """Class of the source cell each local point (m) falls in."""
    px, py = frame.to_5070(x_m, y_m)
    cols = np.floor((px - x0) / cell).astype(np.int64)
    rows = np.floor((y0 - py) / cell).astype(np.int64)
    if cols.min() < 0 or rows.min() < 0 or cols.max() >= classes.shape[1] or rows.max() >= classes.shape[0]:
        raise RuntimeError("a point lies outside the 90 m clip")
    return classes[rows, cols]


def ring_grid(classes, x0, y0, cell, frame: Frame):
    c = (np.arange(RING_N) - (RING_N - 1) / 2) * RING_CELL_M
    x, y = np.meshgrid(c, c)
    return sample(classes, x0, y0, cell, frame, x, y)


def band_frame(half):
    """(n, origin m) of the band grid: the playable class grid extended by BAND_M."""
    n = int(round((2 * half + 2 * BAND_M) / CELL_M))
    return n, -half - BAND_M


def smooth_classes(raw, sigma_cells):
    """Each class's share blurred (Gaussian, sigma in cells), then the largest share; ties
    keep the raw class."""
    ids = np.unique(raw)
    best = np.full(raw.shape, -1.0, np.float32)
    out = raw.copy()
    for cid in ids:
        share = blur2d((raw == cid).astype(np.float32), sigma_cells)
        better = share > best + 1e-6
        out[better] = cid
        best = np.maximum(best, share)
    return out


def blur2d(a, sigma):
    r = int(math.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2).astype(np.float32)
    k /= k.sum()
    out = a
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (r, r)
        p = np.pad(out, pad, mode="edge")
        acc = np.zeros_like(out)
        n = out.shape[axis]
        for i, w in enumerate(k):
            acc += w * np.take(p, np.arange(i, i + n), axis=axis)
        out = acc
    return out


def value_noise(x, y, wavelength, seed):
    """Smooth 0..1 noise at points (m), features about wavelength across, from a seeded
    lattice that covers the points."""
    rng = np.random.default_rng(seed)
    fx, fy = np.asarray(x) / wavelength, np.asarray(y) / wavelength
    ox, oy = math.floor(fx.min()), math.floor(fy.min())
    nx, ny = int(math.floor(fx.max())) - ox + 2, int(math.floor(fy.max())) - oy + 2
    lattice = rng.random((ny, nx))
    i, j = np.floor(fx).astype(np.int64) - ox, np.floor(fy).astype(np.int64) - oy
    tx, ty = fx - np.floor(fx), fy - np.floor(fy)
    tx, ty = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty)
    a = lattice[j, i] * (1 - tx) + lattice[j, i + 1] * tx
    b = lattice[j + 1, i] * (1 - tx) + lattice[j + 1, i + 1] * tx
    return a * (1 - ty) + b * ty


def band_grid(classes, x0, y0, cell, frame: Frame, playable):
    """The band grid (see the module docstring) and its outside mask."""
    half = frame.half
    n, origin = band_frame(half)
    inner = playable.shape[0]
    pad = (n - inner) // 2
    if pad * 2 + inner != n or abs(inner * CELL_M - 2 * half) > 1e-6:
        raise RuntimeError(f"class map {playable.shape} does not fit the band grid {n}")
    c = origin + (np.arange(n) + 0.5) * CELL_M
    x, y = np.meshgrid(c, c)
    raw = sample(classes, x0, y0, cell, frame, x, y)
    out = smooth_classes(raw, SMOOTH_M / CELL_M)
    # The playable map's edge cells, carried outward and thinning out in patches.
    d = np.hypot(np.maximum(np.abs(x) - half, 0.0), np.maximum(np.abs(y) - half, 0.0))
    outside = d > 0
    er = np.clip(np.arange(n) - pad, 0, inner - 1)
    edge = playable[er[:, None], er[None, :]]
    keep_edge = outside & (value_noise(x, y, NOISE_M, SEED) < np.clip(1.0 - d / EDGE_BLEND_M, 0.0, 1.0))
    out = np.where(keep_edge, edge, out)
    out[pad:pad + inner, pad:pad + inner] = playable
    return out.astype(np.uint8), outside


def shares(a, names=NAMES):
    ids, counts = np.unique(a, return_counts=True)
    return {names[int(i)]: round(100.0 * float(c) / a.size, 3) for i, c in zip(ids, counts)}


def agreement(classes, x0, y0, cell, frame: Frame, playable, step=7):
    """Share of playable 10 m cells (every step-th) whose class the 90 m clip gives at the
    cell centre too: how well the two sources agree where both exist."""
    inner = playable.shape[0]
    idx = np.arange(0, inner, step)
    c = -frame.half + (idx + 0.5) * CELL_M
    x, y = np.meshgrid(c, c)
    got = sample(classes, x0, y0, cell, frame, x, y)
    return float((got == playable[idx[:, None], idx[None, :]]).mean())


def edge_continuity(band, pad, inner):
    """Per side, the share of the first band cells past the edge whose class equals the edge
    cell next to them, and the same for the edge cells against the row inside them (the
    playable map's own cell-to-cell agreement), for comparison."""
    out = {}
    sides = {
        "north": (band[pad - 1, pad:pad + inner], band[pad, pad:pad + inner], band[pad + 1, pad:pad + inner]),
        "south": (band[pad + inner, pad:pad + inner], band[pad + inner - 1, pad:pad + inner],
                  band[pad + inner - 2, pad:pad + inner]),
        "west": (band[pad:pad + inner, pad - 1], band[pad:pad + inner, pad], band[pad:pad + inner, pad + 1]),
        "east": (band[pad:pad + inner, pad + inner], band[pad:pad + inner, pad + inner - 1],
                 band[pad:pad + inner, pad + inner - 2]),
    }
    for side, (past, edge, inside) in sides.items():
        out[side] = {"past_vs_edge": round(float((past == edge).mean()), 4),
                     "edge_vs_inside": round(float((edge == inside).mean()), 4)}
    return out


def save_classes(a, path):
    img = Image.fromarray(np.ascontiguousarray(a, np.uint8), "P")
    img.putpalette(PALETTE + [0] * (768 - len(PALETTE)))
    img.save(path, optimize=True)


def preview(ring, half, path):
    pal = np.array([c for _, _, c in pv.CLASSES], np.uint8)
    img = Image.fromarray(pal[ring]).resize((RING_N // 2 + 1, RING_N // 2 + 1), Image.NEAREST)
    s = img.width / RING_N
    c = (RING_N - 1) / 2
    lo, hi = (c - half / RING_CELL_M) * s, (c + half / RING_CELL_M) * s
    ImageDraw.Draw(img).rectangle([lo, lo, hi, hi], outline=(255, 255, 255))
    pv.legend(img).save(path, optimize=True)


def main(gen: Path = GEN, raw_dir: Path = RAW_DIR):
    meta = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
    veg = json.loads((gen / "teton_vegetation.json").read_text(encoding="utf-8"))
    if [c["name"] for c in veg["classes"]] != NAMES:
        raise RuntimeError("teton_vegetation.json has other classes than prepare_vegetation.CLASSES")
    playable = np.asarray(Image.open(gen / veg["class_map"]))
    frame = Frame(meta)
    classes, x0, y0, cell, req, lut, filled = load_source(raw_dir)
    print(f"90 m clip {classes.shape[1]}x{classes.shape[0]}, {filled} developed cells filled")

    ring = ring_grid(classes, x0, y0, cell, frame)
    band, outside = band_grid(classes, x0, y0, cell, frame, playable)
    n, origin = band_frame(frame.half)
    pad = (n - playable.shape[0]) // 2
    agree = agreement(classes, x0, y0, cell, frame, playable)
    cont = edge_continuity(band, pad, playable.shape[0])

    save_classes(ring, gen / "teton_distant_landcover.png")
    save_classes(band, gen / "teton_distant_landcover_band.png")
    preview(ring, frame.half, gen / "teton_distant_landcover_preview.png")
    out = {
        "source": {
            "dataset": "LANDFIRE 2025 Existing Vegetation Type (LF2025_EVT_CONUS), public domain",
            "raster_request": req["url"], "raster_file": f"{RAW_NAME}.tif",
            "crs": "EPSG:5070 NAD83 / Conus Albers", "box_5070": req["box_5070"], "cell_m": SRC_CELL_M,
            "attribute_table": pv.TABLE_URL,
            "classes_by": "prepare_vegetation.CLASS_RULES and fill_from_neighbours (developed cells)",
            "developed_cells_filled": int(filled), "fill_window_cells": fill_window_cells(),
        },
        "classes": [{"id": cid, "name": name, "colour": list(col)} for cid, name, col in pv.CLASSES],
        "ring": {
            "file": "teton_distant_landcover.png", "n": RING_N, "cell_m": RING_CELL_M,
            "frame": "sample (row, col) at x = (col - (n - 1) / 2) * cell_m east, y = (row - (n - 1) / 2) * "
                     "cell_m south of the map centre (prepare_terrain's projection, as the distant height grids)",
            "class_percent": shares(ring),
        },
        "band": {
            "file": "teton_distant_landcover_band.png", "n": n, "cell_m": CELL_M, "origin_m": [origin, origin],
            "band_m": BAND_M, "pad_cells": pad,
            "frame": "cell (row, col) covers x [origin + col * cell_m, +cell_m), y [origin + row * cell_m, +cell_m) "
                     "(m east and south of the map centre); the playable class map is cells pad..pad+2031",
            "smooth_m": SMOOTH_M, "edge_blend_m": EDGE_BLEND_M, "noise_m": NOISE_M, "seed": SEED,
            "outside_class_percent": shares(band[outside]),
        },
        "checks": {
            "playable_agreement_90m": round(agree, 4),
            "playable_agreement_note": "share of playable 10 m cells whose class the 90 m clip also gives at the "
                                       "cell centre (the 90 m clip keeps one 30 m cell in nine)",
            "edge_continuity": cont,
        },
        "evt_classes": {str(code): {"class": c, "rule": r, "proxy": p} for code, (c, r, p) in sorted(lut.items())},
    }
    (gen / "teton_distant_landcover.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"ring classes: {out['ring']['class_percent']}")
    print(f"band outside the map: {out['band']['outside_class_percent']}")
    print(f"90 m clip agrees with the playable class map at {agree:.1%} of its cells")
    for side, v in cont.items():
        print(f"  {side}: first cells past the edge = edge cell {v['past_vs_edge']:.1%} "
              f"(edge = cell inside it {v['edge_vs_inside']:.1%})")
    for name in ("teton_distant_landcover.png", "teton_distant_landcover_band.png",
                 "teton_distant_landcover_preview.png", "teton_distant_landcover.json"):
        print(f"wrote {name}: {(gen / name).stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
