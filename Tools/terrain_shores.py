"""Shape the terrain around each lake so it meets the Water-plugin lake surface cleanly.

The source DEM is hydro-flattened: each lake is a flat area at the water level, and
that flat ground extends past the simplified shoreline polygon the lakes are built
from. The Water plugin keeps the water surface for some distance past the shoreline
and pushes it under the ground wherever the ground there is at or below the water,
so ground at lake level beside the shore shows the surface folding down under it.

The ground must also cross the water level gently: a step of a metre or more across
one 2.5 m quad shows as dark wedges, because the water mesh only knows the shoreline
to about 5 m.

This gives every lake, relative to its shoreline polygon:
- a bed inside the polygon that starts at the bank height and slopes down at
  BEACH_SLOPE for BEACH_M (so the waterline falls just inside the polygon), then
  deepens towards the middle. Ground inside the polygon more than ISLAND_M above the
  water is an island (the polygon is only the outer shore) and is left alone;
- a bank outside it: the ground is raised to at least BANK_HEIGHT_M above the water,
  rising BANK_SLOPE per metre to BANK_FULL_M out and falling at the same rate beyond,
  so it only shows where the real ground beside the shore is low. Ground more than
  MAX_RAISE_M below the bank is a real drop (an outlet, a cliff) and is left alone.

Used by prepare_terrain.py. Run directly to reshape the existing generated heightmap
(no raw DEM needed). Beds are set to a fixed profile and banks are a maximum of one,
so running it twice changes nothing beyond the heightmap's 3.4 cm quantization.
Then re-run make_test_heightmap.py and rebuild the maps.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy import ndimage
from skimage.draw import polygon2mask

BEACH_SLOPE = 0.12
BEACH_M = 10.0
ISLAND_M = 0.5
MAX_LAKE_DEPTH_M = 35.0
BANK_HEIGHT_M = 0.10
BANK_SLOPE = 0.05
BANK_FULL_M = 15.0
MAX_RAISE_M = 3.5
# Beyond this the bank profile is below the water, so it changes nothing.
BANK_REACH_M = 2 * BANK_FULL_M + BANK_HEIGHT_M / BANK_SLOPE


def _window(outline_rc, shape, margin):
    r0 = max(int(np.floor(outline_rc[:, 0].min())) - margin, 0)
    c0 = max(int(np.floor(outline_rc[:, 1].min())) - margin, 0)
    r1 = min(int(np.ceil(outline_rc[:, 0].max())) + margin + 1, shape[0])
    c1 = min(int(np.ceil(outline_rc[:, 1].max())) + margin + 1, shape[1])
    return r0, c0, r1, c1


def shape_shores(height, lakes, quad_m):
    """Reshape `height` (metres, row 0 = north) in place. Each lake is a dict with
    "elevation_m", "area_m2" and "outline_rc", its shoreline polygon in grid (row, col)."""
    margin = int(np.ceil(BANK_REACH_M / quad_m)) + 2
    windows = []
    for lake in lakes:
        rc = np.asarray(lake["outline_rc"], dtype=np.float64)
        r0, c0, r1, c1 = _window(rc, height.shape, margin)
        inside = polygon2mask((r1 - r0, c1 - c0), rc - (r0, c0))
        windows.append((lake, (slice(r0, r1), slice(c0, c1)), inside))

    # Banks first, for every lake, so no lake's bank can fill another lake's bed.
    for lake, win, inside in windows:
        # Grid distance runs from the nearest vertex across the shore; the shore
        # itself is about half a quad closer.
        out_m = np.maximum(ndimage.distance_transform_edt(~inside) * quad_m - quad_m / 2, 0.0)
        rise = np.where(out_m <= BANK_FULL_M, out_m, 2 * BANK_FULL_M - out_m)
        bank = lake["elevation_m"] + BANK_HEIGHT_M + BANK_SLOPE * rise
        h = height[win]
        raise_ = ~inside & (h < bank) & (h > bank - MAX_RAISE_M)
        h[raise_] = bank[raise_]

    for lake, win, inside in windows:
        h = height[win]
        water = inside & (h < lake["elevation_m"] + ISLAND_M)
        in_m = np.maximum(ndimage.distance_transform_edt(water) * quad_m - quad_m / 2, 0.0)
        below_bank = BEACH_SLOPE * np.minimum(in_m, BEACH_M) + MAX_LAKE_DEPTH_M * (
            1 - np.exp(-np.maximum(in_m - BEACH_M, 0.0) / 120.0))
        bed = lake["elevation_m"] + BANK_HEIGHT_M - below_bank
        bed = np.maximum(bed, lake["elevation_m"] - (np.sqrt(lake["area_m2"]) * 0.04 + 2.0))
        h[water] = bed[water]


def world_cm_to_grid(x_cm, y_cm, size_m, quad_m):
    half = size_m / 2
    return (y_cm / 100.0 + half) / quad_m, (x_cm / 100.0 + half) / quad_m


def main():
    gen = Path(__file__).resolve().parents[1] / "SourceData/generated"
    meta = json.loads((gen / "teton_terrain.json").read_text())
    n, quad_m, size_m = meta["verts"], meta["quad_m"], meta["size_m"]
    zmin, zmax = meta["zmin_m"], meta["zmax_m"]
    raw = np.fromfile(gen / meta["heightmap"], dtype="<u2").reshape(n, n)
    height = zmin + raw.astype(np.float64) / 65535.0 * (zmax - zmin)

    lakes = []
    for lake in meta["lakes"]:
        rc = [world_cm_to_grid(x, y, size_m, quad_m) for x, y in lake["outline_cm"]]
        lakes.append({"elevation_m": lake["elevation_m"], "area_m2": lake["area_km2"] * 1e6, "outline_rc": rc})
    before = height.copy()
    shape_shores(height, lakes, quad_m)
    changed = np.abs(height - before) > 0.04  # more than one quantization step
    print(f"reshaped {changed.sum()} vertices; raised up to {np.max(height - before):.2f} m, "
          f"lowered up to {np.max(before - height):.2f} m")

    out = np.clip(np.round((height - zmin) / (zmax - zmin) * 65535.0), 0, 65535).astype("<u2")
    out.tofile(gen / meta["heightmap"])

    # Landmark ground heights come from the heightmap; refresh any the reshaping moved.
    for name, lm in meta["landmarks"].items():
        r, c = world_cm_to_grid(lm["x_cm"], lm["y_cm"], size_m, quad_m)
        elev = float(ndimage.map_coordinates(height, [[r], [c]], order=1)[0])
        if abs(elev - lm["elevation_m"]) > 0.05:  # beyond quantization noise
            print(f"landmark {name}: {lm['elevation_m']:.2f} -> {elev:.2f} m")
            lm["elevation_m"] = elev
            lm["ground_z_cm"] = (elev - meta["ref_elev_m"]) * 100.0
    (gen / "teton_terrain.json").write_text(json.dumps(meta, indent=1))
    print(f"wrote {gen / meta['heightmap']}")


if __name__ == "__main__":
    main()
