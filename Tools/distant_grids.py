"""The distant terrain's height grids in SourceData/generated (WILD-18): their layout and
encoding, and reading them back. numpy and Pillow only, so Tools/distant_mesh.py runs on
any python3 with those (Tools/prepare_distant.py, which writes the grids, needs more).

Each level is a square grid in prepare_terrain.py's projection (metres east and south of
the map centre), centred on the map, sample (row, col) at x = (col - (n - 1) / 2) * cell,
y = (row - (n - 1) / 2) * cell (row 0 north):
  teton_distant_<cell>m.png        16-bit heights: value = (elevation - HEIGHT_BASE_M) / HEIGHT_STEP_M
  teton_distant_<cell>m_water.png  8-bit share of each cell that is a lake (0..255)
  teton_distant.json               the levels, the encoding, the source and its check
And the land cover around the map (WILD-24, Tools/prepare_landcover.py): load_landcover.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

GEN = Path(__file__).resolve().parents[1] / "SourceData/generated"

# (cell m, samples per side). Half-widths 25.6, 51.2 and 99.6 km; the raster ends about
# 99.9 km east and west of the centre, and the bicubic needs a cell beyond the last sample.
LEVELS = ((100.0, 513), (200.0, 513), (400.0, 499))
HEIGHT_BASE_M = 1000.0
HEIGHT_STEP_M = 0.05


def level_name(cell_m: float) -> str:
    return f"teton_distant_{int(cell_m)}m"


def encode_heights(h):
    v = np.round((np.asarray(h, np.float64) - HEIGHT_BASE_M) / HEIGHT_STEP_M)
    if v.min() < 0 or v.max() > 65535:
        raise RuntimeError(f"heights {np.min(h):.1f}..{np.max(h):.1f} m do not fit the 16-bit encoding")
    return v.astype(np.uint16)


def decode_heights(v):
    return HEIGHT_BASE_M + np.asarray(v, np.float64) * HEIGHT_STEP_M


def load_levels(gen: Path = GEN):
    """(meta, [(cell, n, heights float64 m (n, n), water 0..1 (n, n))]) from the generated files."""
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


def load_landcover(gen: Path = GEN):
    """The land cover around the map (Tools/prepare_landcover.py, WILD-24): (meta, ring, band).
    ring: (cell m, n, class ids (n, n)) sampled like the height levels (x = (col - (n - 1) / 2)
    * cell); band: (cell m, origin m, class ids) of 10 m cells over the playable map and the
    band around it (cell (row, col) covers x from origin + col * cell)."""
    meta = json.loads((gen / "teton_distant_landcover.json").read_text(encoding="utf-8"))
    r, b = meta["ring"], meta["band"]
    ring = np.asarray(Image.open(gen / r["file"]), dtype=np.uint8)
    band = np.asarray(Image.open(gen / b["file"]), dtype=np.uint8)
    if ring.shape != (r["n"], r["n"]) or band.shape != (b["n"], b["n"]):
        raise RuntimeError(f"land cover grids {ring.shape}, {band.shape} do not match teton_distant_landcover.json")
    return meta, (float(r["cell_m"]), int(r["n"]), ring), (float(b["cell_m"]), float(b["origin_m"][0]), band)
