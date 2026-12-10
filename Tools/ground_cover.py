"""Ground maps for the terrain material and its grass (WILD-5): turns the vegetation class
map and the lake outlines into two textures on the landscape's 10 m class grid.

Plain Python with numpy and Pillow (system python3 or Tools/.venv), like
nature_placement.py: Unreal's Python has no numpy, so this runs before the editor
(Tools/build_ground.sh and build_tetons.sh run it). It writes, to Saved/Ground/:

  ground_layers.png  RGBA, what the ground is made of (the terrain material blends its
                     layers with these, the terrain's slope and height, and noise):
                       R  rock: bare-rock cells (alpine bedrock, scree, talus)
                       G  snow: snow-and-ice cells
                       B  grass: how grassy the soil is (meadow 1, forest floor low; the
                          rest of the ground is dry soil)
                       A  shore: water cells outside the lake outlines (the Snake River
                          and ponds, which have no water surface): bare, damp soil
  ground_cover.png   RGBA, how dense the landscape grass grows (0..1 of each grass type's
                     full density; the material also thins it on steep ground, rock and
                     snow):
                       R  grass   G  wildflowers   B  sagebrush
                       A  forest: how much of the ground is under trees (the material
                          gives it a needle-and-duff soil, darker and browner)

Both are GROUND_TEXELS square (the class grid padded to a power of two, so the textures
get mipmaps), texel (col, row) = class cell (col, row): row 0 is north (world -Y),
column 0 west (world -X), and cell centres are texel centres, so the material reads them
with UV = (world XY - origin) / (GROUND_TEXELS * cell). Class edges are blurred by
EDGE_BLUR_CELLS so the layers and the grass fade over a few cells instead of stepping.

Lakes: the cover is exactly zero on every texel within LAKE_CLEAR_CELLS of a lake
outline (any 2.5 m sub-cell inside one), so bilinear filtering, and the grass map that
Unreal evaluates at the landscape's 2.5 m vertices, can never put grass inside an
outline. Water cells outside the outlines get no cover either (bare shore).

Also, with --snow, prepares the Windswept Snow texture set for import: the Epic Games
Launcher keeps its download (8K JPEGs) in FabLibrary; this scales them to SNOW_SIZE and
packs occlusion, roughness and height into one ORM texture like the Granite Formations
sets (R occlusion, G roughness, B metallic 0, A height). The PNGs go to Saved/Ground/snow/
(never committed: Fab content); Tools/build_ground.py imports them to /Game/Fab/Megascans.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "SourceData/generated"
OUT_DIR = ROOT / "Saved/Ground"

GROUND_TEXELS = 2048
EDGE_BLUR_CELLS = 1.5
LAKE_SUBCELLS = 4  # lake outlines are rasterised at cell / 4 (2.5 m)
# Cells cleared around every lake cell. The material reads the cover bilinearly, so the
# grass-free margin is narrower than the clearing: with 4 cells it is at least 35 m from
# every outline (2 cells left only about 16 m). The 1/8 test map interpolates the grass
# between landscape vertices 20 m apart, so it needs at least 28 m.
LAKE_CLEAR_CELLS = 4

# Per class: rock, snow, grass (soil grassiness), shore; then grass, wildflowers, sagebrush
# cover. Classes not listed (nodata) are bare soil with no cover.
LAYERS = {
    "lodgepole_pine": (0.0, 0.0, 0.20, 0.0),
    "spruce_fir": (0.05, 0.0, 0.15, 0.0),
    "aspen": (0.0, 0.0, 0.75, 0.0),
    "sagebrush": (0.0, 0.0, 0.70, 0.0),
    "meadow": (0.0, 0.0, 1.0, 0.0),
    "willow_wetland": (0.0, 0.0, 0.90, 0.0),
    "bare_rock": (1.0, 0.0, 0.10, 0.0),
    "snow": (0.3, 1.0, 0.0, 0.0),
    "water": (0.0, 0.0, 0.0, 1.0),
}
COVER = {
    "lodgepole_pine": (0.20, 0.05, 0.03),
    "spruce_fir": (0.12, 0.0, 0.0),
    "aspen": (0.70, 0.50, 0.05),
    "sagebrush": (0.55, 0.25, 1.0),
    "meadow": (1.0, 1.0, 0.08),
    "willow_wetland": (0.90, 0.40, 0.0),
    "bare_rock": (0.08, 0.03, 0.0),
    "snow": (0.0, 0.0, 0.0),
    "water": (0.0, 0.0, 0.0),
}

# Per class: forest share (the cover map's alpha).
FOREST = {"lodgepole_pine": 1.0, "spruce_fir": 1.0, "aspen": 0.4}

FAB_LIBRARY = Path.home() / "Library/Application Support/com.epicgames.eglv2/FabLibrary"
SNOW_SOURCE = "Windswept Snow-0bf606e0/windswept_snow_uephfgudy_8k"
SNOW_PREFIX = "Windswept_Snow_uephfgudy_8K_"
SNOW_SIZE = 2048


class Grid:
    """The class map and lake outlines on the landscape's class grid."""

    def __init__(self, classes, class_ids, lakes, cell_cm, origin_cm):
        self.classes = np.asarray(classes)
        self.cells = self.classes.shape[0]
        if self.classes.shape != (self.cells, self.cells) or self.cells > GROUND_TEXELS:
            raise ValueError(f"class map {self.classes.shape} must be square and at most {GROUND_TEXELS}")
        self.class_ids = dict(class_ids)
        self.lakes = [np.asarray(lake, dtype=np.float64) for lake in lakes]
        self.cell_cm = float(cell_cm)
        self.origin_cm = tuple(float(v) for v in origin_cm)

    @classmethod
    def load(cls, gen: Path = GEN):
        terrain = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
        veg = json.loads((gen / "teton_vegetation.json").read_text(encoding="utf-8"))
        grid = veg["grid"]
        classes = np.asarray(Image.open(gen / "teton_vegetation.png"))
        return cls(classes, {c["name"]: c["id"] for c in veg["classes"]},
                   [lake["outline_cm"] for lake in terrain["lakes"]], grid["cell_m"] * 100.0, grid["origin_cm"])


def per_class(grid: Grid, table, channels):
    """(cells, cells, channels) float32 of each cell's class values from table."""
    lut = np.zeros((max(grid.class_ids.values()) + 1, channels), dtype=np.float32)
    for name, values in table.items():
        if name in grid.class_ids:
            lut[grid.class_ids[name]] = values
    return lut[grid.classes]


def blur(values, sigma):
    """Separable Gaussian blur of (rows, cols, channels), sigma in cells; edge cells repeat."""
    if sigma <= 0:
        return values
    r = int(math.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    out = values.astype(np.float32)
    for axis in (0, 1):
        pad = [(0, 0)] * out.ndim
        pad[axis] = (r, r)
        p = np.pad(out, pad, mode="edge")
        acc = np.zeros_like(out)
        n = out.shape[axis]
        for i, w in enumerate(k):
            acc += w * np.take(p, np.arange(i, i + n), axis=axis)
        out = acc
    return out


def lake_cells(grid: Grid):
    """True for each class cell that any lake outline reaches into (at cell / LAKE_SUBCELLS)."""
    n = grid.cells * LAKE_SUBCELLS
    img = Image.new("L", (n, n), 0)
    draw = ImageDraw.Draw(img)
    scale = LAKE_SUBCELLS / grid.cell_cm
    for poly in grid.lakes:
        pts = [((px - grid.origin_cm[0]) * scale, (py - grid.origin_cm[1]) * scale) for px, py in poly]
        draw.polygon(pts, fill=255, outline=255)
    sub = np.asarray(img) > 0
    return sub.reshape(grid.cells, LAKE_SUBCELLS, grid.cells, LAKE_SUBCELLS).any(axis=(1, 3))


def grow(mask, cells):
    if cells <= 0:
        return mask
    img = Image.fromarray(mask.astype(np.uint8) * 255, mode="L")
    return np.asarray(img.filter(ImageFilter.MaxFilter(2 * cells + 1))) > 0


def to_texture(values):
    """Pad (cells, cells, 4) floats 0..1 to GROUND_TEXELS (repeating the last row and
    column) and quantise to RGBA8."""
    cells = values.shape[0]
    pad = GROUND_TEXELS - cells
    padded = np.pad(values, ((0, pad), (0, pad), (0, 0)), mode="edge")
    return np.clip(np.rint(padded * 255.0), 0, 255).astype(np.uint8)


def build(grid: Grid):
    """The two textures as (GROUND_TEXELS, GROUND_TEXELS, 4) uint8 arrays: layers, cover."""
    layers = blur(per_class(grid, LAYERS, 4), EDGE_BLUR_CELLS)
    cover = blur(per_class(grid, COVER, 3), EDGE_BLUR_CELLS)
    # Bare shore: no cover on water cells, even after the blur spread some onto them.
    water = grid.classes == grid.class_ids.get("water", -1)
    cover[water] = 0.0
    clear = grow(lake_cells(grid), LAKE_CLEAR_CELLS)
    cover[clear] = 0.0
    forest = blur(per_class(grid, {k: (v,) for k, v in FOREST.items()}, 1), EDGE_BLUR_CELLS)
    cover = np.concatenate([cover, forest.astype(cover.dtype)], axis=-1)
    layers_tex, cover_tex = to_texture(layers), to_texture(cover)
    # Padding repeats the edge; the lake clearing must survive quantisation exactly.
    return layers_tex, cover_tex


def sample_bilinear(tex, grid: Grid, x_cm, y_cm):
    """What the material reads at world points: bilinear filtering of the texture (uint8,
    as 0..1), texel centres at cell centres, clamped at the edges. (N, channels)."""
    t = tex.astype(np.float64) / 255.0
    u = (np.asarray(x_cm, dtype=np.float64) - grid.origin_cm[0]) / grid.cell_cm - 0.5
    v = (np.asarray(y_cm, dtype=np.float64) - grid.origin_cm[1]) / grid.cell_cm - 0.5
    n = t.shape[0]
    u0 = np.floor(u).astype(np.int64)
    v0 = np.floor(v).astype(np.int64)
    fu, fv = (u - u0)[:, None], (v - v0)[:, None]
    c = lambda a: np.clip(a, 0, n - 1)  # noqa: E731
    a = t[c(v0), c(u0)]
    b = t[c(v0), c(u0 + 1)]
    d = t[c(v0 + 1), c(u0)]
    e = t[c(v0 + 1), c(u0 + 1)]
    return (a * (1 - fu) + b * fu) * (1 - fv) + (d * (1 - fu) + e * fu) * fv


def write(layers_tex, cover_tex, out_dir: Path = OUT_DIR):
    out_dir.mkdir(parents=True, exist_ok=True)
    Image.fromarray(layers_tex, mode="RGBA").save(out_dir / "ground_layers.png")
    Image.fromarray(cover_tex, mode="RGBA").save(out_dir / "ground_cover.png")
    # The terrain material's default for its ORM texture parameters (no Fab textures).
    Image.new("RGBA", (4, 4), (0, 0, 0, 0)).save(out_dir / "default_masks.png")


def prepare_snow(library: Path = FAB_LIBRARY, out_dir: Path = OUT_DIR / "snow"):
    """Scale the Launcher's Windswept Snow download to SNOW_SIZE PNGs (BC, NRM, ORM).
    Returns the written paths, or [] if the download is not on this machine."""
    src = library / SNOW_SOURCE
    names = {k: src / f"{SNOW_PREFIX}{k}.jpg" for k in ("BaseColor", "Normal", "AO", "Roughness", "Bump")}
    if not all(p.is_file() for p in names.values()):
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    size = (SNOW_SIZE, SNOW_SIZE)

    def load(key, mode):
        with Image.open(names[key]) as im:
            return im.convert(mode).resize(size, Image.Resampling.LANCZOS)

    out = []
    bc = out_dir / "T_WindsweptSnow_BC.png"
    load("BaseColor", "RGB").save(bc)
    nrm = out_dir / "T_WindsweptSnow_NRM.png"
    load("Normal", "RGB").save(nrm)
    ao, rough, bump = load("AO", "L"), load("Roughness", "L"), load("Bump", "L")
    zero = Image.new("L", size, 0)
    orm = out_dir / "T_WindsweptSnow_ORM.png"
    Image.merge("RGBA", (ao, rough, zero, bump)).save(orm)
    out += [bc, nrm, orm]
    return out


def boxes_vs_polygon(boxes, poly):
    """For each box (N x 4: min x, min y, max x, max y): (touching, inside). touching: it
    overlaps the polygon (a corner inside it, or an edge of the polygon crossing the box);
    inside: all of it lies within the polygon."""
    from nature_placement import point_in_polygon
    x0, y0, x1, y1 = (boxes[:, i] for i in range(4))
    corners = np.zeros(len(boxes), dtype=int)
    for cx, cy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
        corners += point_in_polygon(cx, cy, poly)
    crossed = np.zeros(len(boxes), dtype=bool)
    a, b = poly, np.roll(poly, -1, axis=0)
    for (px, py), (qx, qy) in zip(a, b):
        # Segment against each box (slab test); covers vertices inside a box as well.
        dx, dy = qx - px, qy - py
        t0, t1 = np.zeros(len(boxes)), np.ones(len(boxes))
        ok = np.ones(len(boxes), dtype=bool)
        for d, p0, lo, hi in ((dx, px, x0, x1), (dy, py, y0, y1)):
            if abs(d) < 1e-12:
                ok &= (p0 >= lo) & (p0 <= hi)
                continue
            ta, tb = (lo - p0) / d, (hi - p0) / d
            t0 = np.maximum(t0, np.minimum(ta, tb))
            t1 = np.minimum(t1, np.maximum(ta, tb))
        crossed |= ok & (t0 <= t1)
    return (corners > 0) | crossed, (corners == 4) & ~crossed


def check_lakes(out_dir: Path = OUT_DIR, gen: Path = GEN):
    """Count the landscape grass clusters (written by a game run with -GroundCoverCheck to
    Saved/Ground/cover_clusters.bin) that lie inside a lake outline, and those whose bounds
    straddle one; returns the number inside (the check fails on those only). Raises
    ValueError if the file holds no clusters. A cluster's bounds hold all of its plants (a few
    for grass, up to ~50 sparse flowers), so a cluster inside means plants in a lake, and
    none touching means no plant within reach of a lake at all."""
    import nature_assets
    kind_of = {p: k for k, v in nature_assets.load().items() for p in v["near"] + v["far"]}
    grid = Grid.load(gen)
    index = json.loads((out_dir / "cover_clusters.json").read_text(encoding="utf-8"))
    rec = np.fromfile(out_dir / "cover_clusters.bin", dtype="<f4").reshape(-1, 5).astype(np.float64)
    if len(rec) != sum(g["clusters"] for g in index):
        raise ValueError("cover_clusters.bin does not match its .json; rerun the game with -GroundCoverCheck")
    if len(rec) == 0:
        # No grass at all is a broken run (no material, no grass types), not a pass.
        raise ValueError("cover_clusters.bin holds no grass clusters; rerun the game with -GroundCoverCheck "
                         "where grass grows")
    per_kind, start = {}, 0
    for g in index:
        part = rec[start:start + g["clusters"]]
        start += g["clusters"]
        touching = np.zeros(len(part), dtype=bool)
        inside = np.zeros(len(part), dtype=bool)
        for poly in grid.lakes:
            lo, hi = poly.min(axis=0), poly.max(axis=0)
            near = (part[:, 2] >= lo[0]) & (part[:, 0] <= hi[0]) & (part[:, 3] >= lo[1]) & (part[:, 1] <= hi[1])
            if near.any():
                idx = np.nonzero(near)[0]
                t, i = boxes_vs_polygon(part[idx, :4], poly)
                touching[idx] |= t
                inside[idx] |= i
        kind = kind_of.get(g["mesh"], g["mesh"])
        k = per_kind.setdefault(kind, [0, 0, 0, 0, 0])
        k[0] += int(inside.sum())
        k[1] += int(touching.sum())
        k[2] += len(part)
        k[3] += int(part[touching, 4].sum())
        k[4] += int(part[:, 4].sum())
    for kind, (n_in, n_touch, of, plants, all_plants) in sorted(per_kind.items()):
        print(f"Wilderness ground lake check: {kind}: {of} clusters ({all_plants} plants); {n_in} inside a lake "
              f"outline, {n_touch} straddling one (their bounds hold {plants} plants)")
    total = sum(v[0] for v in per_kind.values())
    print(f"Wilderness ground lake check: {total} clusters inside the {len(grid.lakes)} lake outlines, "
          f"{sum(v[1] for v in per_kind.values())} straddling a shore")
    return total


def main():
    parser = argparse.ArgumentParser(description="Write the terrain's ground maps (WILD-5) to Saved/Ground.")
    parser.add_argument("--snow", action="store_true",
                        help="also prepare the Windswept Snow textures from the Launcher's FabLibrary folder")
    parser.add_argument("--check-lakes", action="store_true",
                        help="instead, count the grass clusters in Saved/Ground/cover_clusters.bin (written "
                             "by a game run with -GroundCoverCheck) inside lake outlines; exit 1 if any, "
                             "or if the file holds no clusters")
    args = parser.parse_args()
    if args.check_lakes:
        try:
            inside = check_lakes()
        except ValueError as e:
            print(f"Wilderness ground lake check: FAIL: {e}")
            sys.exit(1)
        sys.exit(1 if inside else 0)
    grid = Grid.load()
    layers_tex, cover_tex = build(grid)
    write(layers_tex, cover_tex)
    covered = (cover_tex[: grid.cells, : grid.cells, :3] > 0).mean(axis=(0, 1))
    print(f"Wilderness ground: wrote {OUT_DIR / 'ground_layers.png'} and ground_cover.png "
          f"({GROUND_TEXELS} px); cover on {covered[0]:.0%} grass, {covered[1]:.0%} wildflowers, "
          f"{covered[2]:.0%} sagebrush of the map")
    if args.snow:
        written = prepare_snow()
        if written:
            print(f"Wilderness ground: prepared {len(written)} snow textures in {OUT_DIR / 'snow'}")
        else:
            print(f"Wilderness ground: no Windswept Snow download in {FAB_LIBRARY / SNOW_SOURCE}; "
                  "the snow keeps its plain colour", file=sys.stderr)


if __name__ == "__main__":
    main()
