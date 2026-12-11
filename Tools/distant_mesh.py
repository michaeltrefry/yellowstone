"""The distant terrain mesh around the playable map (WILD-18): from the height grids that
Tools/prepare_distant.py made (SourceData/generated/teton_distant*) to
Saved/Distant/distant_mesh.bin, which Tools/build_distant.py turns into the static mesh
/Game/Terrain/SM_DistantTerrain.

Plain Python with numpy and Pillow (system python3 or Tools/.venv), like
nature_placement.py: Unreal's Python has no numpy, so this runs before the editor
(Tools/build_distant.sh and build_tetons.sh run it). About 10 s.

The mesh is a square ring with a hole where the playable map is (world cm, the map's own
frame: X east, Y south, Z = (elevation - ref_elev) * 100):

- Rim: a vertex every RIM_STEP_M along the playable map's edge, at the playable heightmap's
  own height there (the landscape's Nanite mesh has a vertex every 5 m), or at the water
  level where the edge crosses a lake. So the distant terrain starts exactly where the
  landscape ends.
- Curtain and apron: two loops CURTAIN_M and APRON_M inside the edge, each vertex the rim
  vertex moved straight inward (clamped at the corners), APRON_DROP_M under the lowest
  landscape within APRON_REACH_M. The strip from the rim drops almost vertically, and
  stays under the landscape (and, in a lake, under the water level at the edge); if the
  landscape's edge and the rim ever part, the gap shows ground, not the sky.
- Rings of grid quads, coarser further out (RINGS: 100 m cells to 20 km from the centre,
  200 m to 40 km, 400 m to 99.6 km), joined to each other and to the rim by strips of
  triangles that zip two loops of different spacing together.
- Skirt: past the data (99.6 km), three more loops out to 300 km (SKIRT), a smooth plain at
  the outer ring's heights, so everything below the horizon is ground under the same fog.
  Without it the sky atmosphere's planet showed there, a darker blue band under the
  horizon with the ring's edge against it.

Heights: the 100 m data is smoother than the playable map's 10 m data, so along the edge
the two differ (5 m on average, up to about 60 m on cliffs). The difference at the rim,
smoothed along the edge over DELTA_SMOOTH_M, is added to the distant heights and fades out
over DELTA_FADE_M; what the smoothing leaves is added in full on the first ring's inner
loop and fades out over RESIDUAL_FADE_M. So the first ring meets the rim the way the 100 m
data slopes there (within 0.1 m). Then the Earth's curvature: every vertex drops by
d^2 / (2 R), d its distance from the playable square (0 at the edge, so the flat playable
map and the ring meet; 629 m at the ring's outer edge straight out from a side, 1258 m at
its corners). The material adds the drop back for its elevation rules.

What the ground is made of, for the material (build_distant.py): per vertex, the terrain
material's four layer weights (grass, dirt, rock, snow) and the forest share, plus the lake
share (prepare_distant's water grids). The layer rules (build_ground's COMMON_HLSL and
WEIGHTS_HLSL: rock on steep and alpine ground, snow above a noisy snowline, ...) depend on
10 m slopes and noise, so they cannot run on a 100 m mesh: smoothed slopes would turn the
distant mountains to snow. Instead layer_weights evaluates them on the playable map's 10 m
class cells, and the averages stand in for what the eye sees from afar. At the rim each
vertex takes its own edge cell's values. Further out (WILD-24) they come from the real land
cover (Tools/prepare_landcover.py: LANDFIRE classes, the playable map's nine): per class, a
table fitted on the playable map's cells of that class (their mean values by elevation and
by slope measured at the ring's cell size, fit_class_tables), mixed by each vertex's share
of each class (class_shares); so a forest is forest, a sagebrush flat sage and soil, and
snow lies where the land cover has snow or, as on the playable map, above its snowline.
The rim's values blend in over COVER_FADE_M. The editor puts them in the mesh's UV
channels (see UWildernessBuildLibrary::BuildDistantTerrainMesh). Normals come from the
final heights (central differences); the rim takes the playable heightmap's normal, the
curtain and apron point straight up.

surface_height gives the mesh's own surface (the triangles' heights) at any point past the
edge: nature_placement.py stands the trees and rocks past the edge on it, and the ground
cover past the edge (write_edge_cover) is placed on it.

Run:  Tools/.venv/bin/python -I Tools/distant_mesh.py
"""

from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ground_cover  # noqa: E402
import distant_grids  # noqa: E402
from nature_placement import point_in_polygon  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "SourceData/generated"
OUT_DIR = ROOT / "Saved/Distant"
OUT_BIN = OUT_DIR / "distant_mesh.bin"

# The rim's vertex spacing: the landscape's own (quad_m).
RIM_STEP_M = 2.5
# Under the landscape: a steep curtain from the rim down to CURTAIN_M inside, then a strip
# to the apron APRON_M inside, every vertex APRON_DROP_M below the lowest landscape within
# APRON_REACH_M of it (which covers every triangle it is part of).
CURTAIN_M = 0.5
APRON_M = 20.0
APRON_DROP_M = 3.0
APRON_REACH_M = 30.0
# (level cell m, inner half-width m, outer half-width m); both multiples of the cell.
RINGS = ((100.0, 10200.0, 20000.0), (200.0, 20400.0, 40000.0), (400.0, 40800.0, 99600.0))
# Past the data the skirt runs on to SKIRT's last half-width (the horizon from the highest
# summit, 4.2 km up, is about 170 km away over land at 2000 m): loops (half-width m, step m).
# Its height is the outer ring's, smoothed along it over SKIRT_SMOOTH_M, settling to their
# mean over SKIRT_SETTLE_M.
SKIRT = ((120000.0, 1600.0), (180000.0, 6000.0), (300000.0, 20000.0))
SKIRT_SMOOTH_M = 8000.0
SKIRT_SETTLE_M = 30000.0
DELTA_SMOOTH_M = 150.0
DELTA_FADE_M = 1000.0
# What the 150 m smoothing leaves of the rim's difference is added in full on the first
# ring's inner loop (40 m out) and faded out over the next RESIDUAL_FADE_M, so the first
# ring meets the rim with the 100 m data's own slope instead of a step of up to 55 m.
RESIDUAL_FADE_M = 200.0
# The sky atmosphere's planet radius (Unreal's default bottom radius), so the ring curves
# away like the planet under the sky.
EARTH_RADIUS_M = 6360000.0
# Elevation and slope bins of the fitted class table.
FIT_ELEV_M = (1900.0, 4200.0, 100.0)
FIT_SLOPE_DEG = (0.0, 60.0, 5.0)
FIT_MIN_CELLS = 30
# Per-class tables (WILD-24): a bin needs this many 10 m cells of the class (3 ha).
FIT_MIN_CLASS_CELLS = 300
# The rim's own values blend into the land cover's over this distance from the edge (m).
COVER_FADE_M = 200.0
# The class map's cell (ground_cover.py / teton_vegetation.json).
CLASS_CELL_M = 10.0
# The rim's class values are smoothed along the edge over this (m).
RIM_SMOOTH_M = 20.0
# The layer weights, the forest share, and how much grass and sagebrush grow (the cover map).
CHANNELS = ("grass", "dirt", "rock", "snow", "forest", "grass_cover", "sage_cover")
MAGIC = b"WDM2"


# --- loops and strips -----------------------------------------------------------------

def square_loop(half: float, step: float):
    """Points every step along the square of half-width half, clockwise on the map (north
    edge west to east, then east edge north to south, ...), starting at the north-west
    corner (-half, -half), without repeating it. Also t: side index + fraction along it."""
    n = int(round(2 * half / step))
    if abs(n * step - 2 * half) > 1e-6 * max(half, 1.0):
        raise ValueError(f"half-width {half} is not a whole number of {step} steps")
    f = np.arange(n) / n
    s = -half + 2 * half * f
    sides = [np.stack([s, np.full(n, -half)], 1),          # north, west to east
             np.stack([np.full(n, half), s], 1),           # east, north to south
             np.stack([-s, np.full(n, half)], 1),          # south, east to west
             np.stack([np.full(n, -half), -s], 1)]         # west, south to north
    pts = np.concatenate(sides)
    t = np.concatenate([k + f for k in range(4)])
    return pts, t


def zipper(ta, tb):
    """Triangles joining two closed loops with parameters ta, tb (increasing, both from 0
    to 4): rows (loop, index) triples as an (M, 3, 2) array, loop 0 = a, 1 = b."""
    na, nb = len(ta), len(tb)
    ta_ext = np.append(ta, 4.0)
    tb_ext = np.append(tb, 4.0)
    tris = []
    i = j = 0
    while i < na or j < nb:
        adv_a = j >= nb or (i < na and ta_ext[i + 1] <= tb_ext[j + 1])
        if adv_a:
            tris.append(((0, i % na), (1, j % nb), (0, (i + 1) % na)))
            i += 1
        else:
            tris.append(((0, i % na), (1, j % nb), (1, (j + 1) % nb)))
            j += 1
    return np.asarray(tris, dtype=np.int64)


def orient_up(tris, xy):
    """Reorder each triangle so Unreal sees its face from above: Unreal's face normal is
    (P2 - P0) x (P1 - P0), so the 2D cross (P1 - P0) x (P2 - P0) must be negative."""
    p0, p1, p2 = xy[tris[:, 0]], xy[tris[:, 1]], xy[tris[:, 2]]
    cross = (p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1]) - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0])
    out = tris.copy()
    flip = cross > 0
    out[flip, 1], out[flip, 2] = tris[flip, 2], tris[flip, 1]
    return out, cross


def ring_quads(n: int, cell: float, inner: float, outer: float):
    """Lattice quads (row, col of the north-west corner) of an n x n level grid (centred,
    spacing cell) that lie between the squares of half-width inner and outer."""
    half = (n - 1) / 2 * cell
    lo = -half + np.arange(n - 1) * cell
    hi = lo + cell
    r, c = np.meshgrid(np.arange(n - 1), np.arange(n - 1), indexing="ij")
    x0, x1, y0, y1 = lo[c], hi[c], lo[r], hi[r]
    inside_outer = (x0 >= -outer - 1e-6) & (x1 <= outer + 1e-6) & (y0 >= -outer - 1e-6) & (y1 <= outer + 1e-6)
    in_hole = (x0 >= -inner - 1e-6) & (x1 <= inner + 1e-6) & (y0 >= -inner - 1e-6) & (y1 <= inner + 1e-6)
    keep = inside_outer & ~in_hole
    return r[keep], c[keep]


def loop_lattice_index(n: int, cell: float, half: float):
    """(row, col) on an n x n level grid of each point of square_loop(half, cell)."""
    pts, _ = square_loop(half, cell)
    centre = (n - 1) / 2
    col = np.rint(pts[:, 0] / cell + centre).astype(np.int64)
    row = np.rint(pts[:, 1] / cell + centre).astype(np.int64)
    return row, col


# --- inputs ---------------------------------------------------------------------------

class Playable:
    """The playable heightmap (memory-mapped) and its frame."""

    def __init__(self, gen: Path = GEN):
        self.meta = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
        n = self.meta["verts"]
        self.n = n
        self.raw = np.memmap(gen / self.meta["heightmap"], dtype="<u2", mode="r", shape=(n, n))
        self.quad = self.meta["quad_m"]
        self.half = self.meta["size_m"] / 2
        self.ref = self.meta["ref_elev_m"]
        self.lakes = [(np.asarray(lake["outline_cm"], np.float64) / 100.0, lake["elevation_m"])
                      for lake in self.meta["lakes"]]

    def elev(self, rows, cols):
        v = np.asarray(self.raw[rows, cols], np.float64)
        return self.meta["zmin_m"] + v / 65535.0 * (self.meta["zmax_m"] - self.meta["zmin_m"])

    def index(self, x_m, y_m):
        return (np.rint((np.asarray(y_m) + self.half) / self.quad).astype(np.int64),
                np.rint((np.asarray(x_m) + self.half) / self.quad).astype(np.int64))

    def lake_level(self, x_m, y_m):
        """Water level of the lake each point is inside, or nan."""
        out = np.full(np.shape(x_m), np.nan)
        for poly, level in self.lakes:
            inside = point_in_polygon(x_m, y_m, poly)
            out[inside] = level
        return out

    def normals(self, x_m, y_m):
        """The heightmap's normal at the vertices nearest the points (one-sided at the edge)."""
        r, c = self.index(x_m, y_m)
        n = self.n
        rp, rm = np.clip(r + 1, 0, n - 1), np.clip(r - 1, 0, n - 1)
        cp, cm = np.clip(c + 1, 0, n - 1), np.clip(c - 1, 0, n - 1)
        dzdx = (self.elev(r, cp) - self.elev(r, cm)) / ((cp - cm) * self.quad)
        dzdy = (self.elev(rp, c) - self.elev(rm, c)) / ((rp - rm) * self.quad)
        return normalize(np.stack([-dzdx, -dzdy, np.ones_like(dzdx)], 1))


def normalize(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def bin_index(values, spec):
    lo, hi, step = spec
    return np.clip(((np.asarray(values) - lo) // step).astype(np.int64), 0, int(round((hi - lo) / step)) - 1)


def slope_deg(z, cell):
    gy, gx = np.gradient(z, cell)
    return np.degrees(np.arctan(np.hypot(gx, gy)))


# --- what the ground is made of ---------------------------------------------------------

def _hash(px, py):
    """COMMON_HLSL's F.hash (build_ground.py), in numpy."""
    p3x, p3y, p3z = (np.modf(px * 0.1031)[0] % 1.0, np.modf(py * 0.1031)[0] % 1.0, np.modf(px * 0.1031)[0] % 1.0)
    d = p3x * (p3y + 33.33) + p3y * (p3z + 33.33) + p3z * (p3x + 33.33)
    p3x, p3y, p3z = p3x + d, p3y + d, p3z + d
    return ((p3x + p3y) * p3z) % 1.0


def _vnoise(x, y):
    ix, iy = np.floor(x), np.floor(y)
    fx, fy = x - ix, y - iy
    ux, uy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = _hash(ix, iy), _hash(ix + 1, iy)
    c, d = _hash(ix, iy + 1), _hash(ix + 1, iy + 1)
    return (a + (b - a) * ux) * (1 - uy) + (c + (d - c) * ux) * uy


def fbm(x, y, octaves):
    """COMMON_HLSL's F.fbm: value noise, octaves summed and scaled to about 0..1."""
    v = np.zeros(np.shape(x))
    a = 0.5
    for _ in range(octaves):
        v += a * _vnoise(x, y)
        x, y = x * 2.03 + 17.1, y * 2.03 + 17.1
        a *= 0.5
    return v / (1.0 - a * 2.0)


def layer_weights(elev, flatness, cls, x, y):
    """The terrain material's layer weights (build_ground.COMMON_HLSL and WEIGHTS_HLSL) at
    points: elevation (m), flatness (the normal's Z), the class layers cls (..., 4: rock, snow,
    grass, shore) and the position (m). Returns (..., 4): grass, dirt, rock, snow."""
    sat = lambda v: np.clip(v, 0.0, 1.0)  # noqa: E731
    macro = fbm(x / 450.0, y / 450.0, 4)
    mid = fbm(x / 40.0, y / 40.0, 4)
    patchy = fbm(x / 8.0, y / 8.0, 3)
    slope = 1.0 - flatness
    snow_line = 3050.0 + (macro - 0.5) * 450.0
    treeline = 2950.0 + (macro - 0.5) * 300.0
    steep = sat((slope - 0.30 + (mid - 0.5) * 0.15) / 0.12)
    alpine = sat((elev - treeline) / 220.0)
    snow_h = sat((elev - snow_line) / 140.0)
    snow_flat = sat((flatness - 0.50 + (mid - 0.5) * 0.2) / 0.15)
    snow = np.maximum(snow_h, cls[..., 1] * sat((elev - 2600.0) / 300.0)) * snow_flat
    rock = sat(np.maximum(np.maximum(steep, alpine * 0.75), cls[..., 0] * (0.45 + 0.55 * mid)))
    grassy = sat(cls[..., 2] + (patchy - 0.5) * 0.6 + (mid - 0.5) * 0.2 - cls[..., 3])
    return np.stack([(1 - rock) * (1 - snow) * grassy, (1 - rock) * (1 - snow) * (1 - grassy),
                     rock * (1 - snow), snow], axis=-1)


class Ground:
    """The playable map's ground as the terrain material draws it: per 10 m class cell, the
    layer weights (layer_weights at the cell's centre, with the normal of the 10 m heights)
    and the forest share; and per 100 m block whether it is land (no lake, little shore)."""

    def __init__(self, playable: Playable, layers_tex, cover_tex, grid=None):
        cells = int(round(playable.meta["size_m"] / CLASS_CELL_M))
        per = int(round(CLASS_CELL_M / playable.quad))
        idx = per * np.arange(cells) + per // 2
        z = playable.elev(idx[:, None], idx[None, :])
        gy, gx = np.gradient(z, CLASS_CELL_M)
        flatness = 1.0 / np.sqrt(1.0 + gx * gx + gy * gy)
        coord = idx * playable.quad - playable.half
        x, y = np.meshgrid(coord, coord)
        cls = layers_tex[:cells, :cells].astype(np.float64) / 255.0
        forest = cover_tex[:cells, :cells, 3].astype(np.float64) / 255.0
        plants = cover_tex[:cells, :cells][..., [0, 2]].astype(np.float64) / 255.0
        self.half = playable.half
        self.cells = cells
        self.z = z
        self.values = np.concatenate([layer_weights(z, flatness, cls, x, y), forest[..., None], plants], axis=-1)
        k = int(round(100.0 / CLASS_CELL_M))
        shore = _blocks(cls[..., 3], k)
        bx, by = _blocks(x, k), _blocks(y, k)
        self.land100 = (shore < 0.5) & np.isnan(playable.lake_level(bx.ravel(), by.ravel())).reshape(bx.shape)
        if grid is not None:
            # The class of each 10 m cell and whether a lake outline reaches into it.
            self.class_id = np.asarray(grid.classes)[:cells, :cells]
            self.lake = ground_cover.lake_cells(grid)[:cells, :cells]

    def class_blocks(self, size_m, nclass):
        """Per 100 m block: elevation, slope (deg) measured at size_m, and per class the number
        of its 10 m cells outside the lake outlines (nb, nb, nclass) and the sum of their
        values (nb, nb, nclass, channels)."""
        z, slope, _, _ = self.blocks(size_m)
        nb = z.shape[0]
        k = int(round(100.0 / CLASS_CELL_M))
        m = nb * k
        ch = self.values.shape[-1]
        ids = self.class_id[:m, :m]
        land = ~self.lake[:m, :m]
        vals = self.values[:m, :m]
        counts = np.zeros((nb, nb, nclass))
        sums = np.zeros((nb, nb, nclass, ch))
        for c in range(nclass):
            sel = (ids == c) & land
            if not sel.any():
                continue
            counts[..., c] = sel.reshape(nb, k, nb, k).sum(axis=(1, 3))
            sums[..., c, :] = (vals * sel[..., None]).reshape(nb, k, nb, k, ch).sum(axis=(1, 3))
        return z, slope, sums, counts

    def blocks(self, size_m):
        """(elevation, slope deg, values, land) of the 100 m blocks, the slope measured at
        size_m: the slope of size_m block means, which is what a mesh of that cell size has."""
        k100 = int(round(100.0 / CLASS_CELL_M))
        z = _blocks(self.z, k100)
        k = int(round(size_m / 100.0))
        slope = np.repeat(np.repeat(slope_deg(_blocks(z, k), size_m), k, 0), k, 1)
        pad = z.shape[0] - slope.shape[0]
        slope = np.pad(slope, ((0, pad), (0, pad)), mode="edge")
        return z, slope, _blocks(self.values, k100), self.land100

    def at(self, x, y):
        """Values of the class cells at points (m), nearest cell."""
        c = np.clip(((np.asarray(x) + self.half) / CLASS_CELL_M).astype(np.int64), 0, self.cells - 1)
        r = np.clip(((np.asarray(y) + self.half) / CLASS_CELL_M).astype(np.int64), 0, self.cells - 1)
        return self.values[r, c]


def _blocks(a, k):
    """Means of k x k blocks of a (rows, cols, ...) array, cut to whole blocks."""
    m = (min(a.shape[0], a.shape[1]) // k) * k
    return a[:m, :m].reshape(m // k, k, m // k, k, *a.shape[2:]).mean(axis=(1, 3))


def fit_table(elev, slope, values, land):
    """(elev bins, slope bins, channels) table of the mean values of the land blocks by
    elevation and slope. A bin with fewer than FIT_MIN_CELLS blocks takes the nearest bin
    that has enough, a 100 m elevation step counting as far as two 5 degree slope steps
    (elevation decides snow and the treeline)."""
    table, count = fit_weighted(elev[land], slope[land], values[land], np.ones(int(land.sum())), FIT_MIN_CELLS)
    if table is None:
        raise RuntimeError("no elevation and slope bin has enough playable blocks to fit")
    return table, count


def fit_weighted(elev, slope, sums, counts, min_count):
    """Like fit_table, from per-sample value sums and counts: (table, count per bin), or
    (None, count) if no bin reaches min_count."""
    eb, sb = bin_index(elev, FIT_ELEV_M), bin_index(slope, FIT_SLOPE_DEG)
    ne = int(round((FIT_ELEV_M[1] - FIT_ELEV_M[0]) / FIT_ELEV_M[2]))
    ns = int(round((FIT_SLOPE_DEG[1] - FIT_SLOPE_DEG[0]) / FIT_SLOPE_DEG[2]))
    ch = sums.shape[-1]
    total = np.zeros((ne, ns, ch))
    count = np.zeros((ne, ns))
    np.add.at(total, (eb, sb), sums)
    np.add.at(count, (eb, sb), counts)
    ok = count >= min_count
    if not ok.any():
        return None, count
    table = np.zeros((ne, ns, ch))
    table[ok] = total[ok] / count[ok][:, None]
    fe, fs = np.nonzero(ok)
    for e, s in zip(*np.nonzero(~ok)):
        j = np.argmin(4.0 * (fe - e) ** 2 + (fs - s) ** 2)
        table[e, s] = table[fe[j], fs[j]]
    return table, count


def fit_class_tables(ground: Ground, size_m, nclass):
    """(nclass, elev bins, slope bins, channels): per class, the values of the playable map's
    cells of that class by elevation and slope (fit_weighted, FIT_MIN_CLASS_CELLS). A class
    with too few cells anywhere takes the table of all land (fit_table)."""
    z, slope, sums, counts = ground.class_blocks(size_m, nclass)
    overall = fit_table(*ground.blocks(size_m))[0]
    out = np.empty((nclass,) + overall.shape)
    for c in range(nclass):
        table, _ = fit_weighted(z.ravel(), slope.ravel(), sums[..., c, :].reshape(-1, sums.shape[-1]),
                                counts[..., c].ravel(), FIT_MIN_CLASS_CELLS)
        out[c] = overall if table is None else table
    return out


def class_shares(ring, ring_cell, cell, n, nclass):
    """(n, n, nclass): each class's share around each sample of a level of n samples cell
    apart, from the land cover ring grid (sampled every ring_cell on the same centre),
    tent-filtered over about two of the level's cells (so a 400 m vertex stands for the
    ground around it, not the one 100 m sample under it)."""
    w = int(round(cell / ring_cell))
    big = ring.shape[0]
    idx = (big - 1) // 2 + np.rint((np.arange(n) - (n - 1) / 2) * w).astype(np.int64)
    off = np.arange(-w, w + 1)
    kern = (w + 1 - np.abs(off)).astype(np.float64)
    kern /= kern.sum()
    rows = np.clip(idx[:, None] + off[None, :], 0, big - 1)
    out = np.zeros((n, n, nclass))
    for c in np.unique(ring):
        ind = (ring == c).astype(np.float64)
        a = np.einsum("rk,rkj->rj", np.broadcast_to(kern, rows.shape), ind[rows])        # (n, big)
        out[..., int(c)] = np.einsum("ck,rck->rc", np.broadcast_to(kern, rows.shape), a[:, rows])
    return out


def mix_classes(tables, shares, elev, slope):
    """Values at points: each class's table at the point's elevation and slope, weighted by
    the point's class shares (..., nclass)."""
    eb, sb = bin_index(elev, FIT_ELEV_M), bin_index(slope, FIT_SLOPE_DEG)
    return np.einsum("...k,k...c->...c", shares, tables[:, eb, sb])


# --- the mesh -------------------------------------------------------------------------

class MeshBuilder:
    def __init__(self):
        self.pos = []      # (k, 3) cm
        self.nrm = []
        self.col = []      # (k, len(CHANNELS)) 0..1
        self.water = []
        self.tris = []
        self.count = 0

    def add(self, pos_cm, nrm, col, water):
        start = self.count
        self.pos.append(np.asarray(pos_cm, np.float64))
        self.nrm.append(np.asarray(nrm, np.float64))
        self.col.append(np.asarray(col, np.float64))
        self.water.append(np.asarray(water, np.float64))
        self.count += len(pos_cm)
        return np.arange(start, self.count)

    def triangles(self, tris):
        """Add a group of triangles, all wound the same way round (either way)."""
        self.tris.append(np.asarray(tris, np.int64))

    def finish(self):
        pos = np.concatenate(self.pos)
        # Within a group every triangle must wind the same way before orient_up evens them
        # out: one that winds the other way is folded over its neighbours.
        folded = 0
        for group in self.tris:
            _, cross = orient_up(group, pos[:, :2])
            folded += int(min((cross > 0).sum(), (cross < 0).sum()))
        tris = np.concatenate(self.tris)
        tris, cross = orient_up(tris, pos[:, :2])
        if (np.abs(cross) < 1e-3).any():
            raise RuntimeError(f"{int((np.abs(cross) < 1e-3).sum())} degenerate triangle(s)")
        return {"pos": pos, "nrm": np.concatenate(self.nrm), "col": np.clip(np.concatenate(self.col), 0, 1),
                "water": np.clip(np.concatenate(self.water), 0, 1), "tris": tris, "folded": folded}


def stitch(builder: MeshBuilder, ids_a, t_a, ids_b, t_b):
    """Add the strip of triangles between two loops of vertex ids."""
    z = zipper(t_a, t_b)
    tri = np.empty(z.shape[:2], np.int64)
    for k in range(3):
        loop, idx = z[:, k, 0], z[:, k, 1]
        tri[:, k] = np.where(loop == 0, ids_a[np.minimum(idx, len(ids_a) - 1)], ids_b[np.minimum(idx, len(ids_b) - 1)])
    builder.triangles(tri)


INWARD = np.array([[0.0, 1.0], [-1.0, 0.0], [0.0, -1.0], [1.0, 0.0]])  # per side of square_loop


def inset_loop(xy, t, dist, half):
    """Each point of a square_loop moved dist inward, square to its side and clamped to the
    smaller square (so points near a corner meet at its corner). Returns the distinct points
    in order and, per input point, the index of its point."""
    p = np.clip(xy + INWARD[np.floor(t).astype(np.int64) % 4] * dist, -(half - dist), half - dist)
    key = np.rint(p * 1000).astype(np.int64)
    new = np.ones(len(p), bool)
    new[1:] = (key[1:] != key[:-1]).any(axis=1)
    index = np.cumsum(new) - 1
    points = p[new]
    if (key[-1] == key[0]).all():   # the last points share the first one's
        index[index == index[-1]] = 0
        points = points[:-1]
    return points, index


def strip(builder: MeshBuilder, outer_ids, inner_ids, index):
    """Triangles between a loop and its inset_loop (index from inset_loop)."""
    n = len(outer_ids)
    i = np.arange(n)
    j = (i + 1) % n
    a, bb = outer_ids[i], outer_ids[j]
    c, d = inner_ids[index[i]], inner_ids[index[j]]
    same = index[i] == index[j]
    builder.triangles(np.concatenate([np.stack([a[same], bb[same], c[same]], 1),
                                      np.stack([a[~same], bb[~same], d[~same]], 1),
                                      np.stack([a[~same], d[~same], c[~same]], 1)]))


def curvature_drop_m(x, y, half):
    """Earth-curvature drop (m) of points at x, y (m) outside the playable square."""
    dx = np.maximum(np.abs(x) - half, 0.0)
    dy = np.maximum(np.abs(y) - half, 0.0)
    return (dx * dx + dy * dy) / (2.0 * EARTH_RADIUS_M)


def rim_param(x, y, half):
    """Perimeter parameter (square_loop's t) of the nearest point of the square's edge."""
    px, py = np.clip(x, -half, half), np.clip(y, -half, half)
    # Which side: the one the point is furthest out from (ties go to the earlier side).
    out_n, out_e = -half - y, x - half
    out_s, out_w = y - half, -half - x
    side = np.argmax(np.stack([out_n, out_e, out_s, out_w]), axis=0)
    frac = np.select([side == 0, side == 1, side == 2, side == 3],
                     [(px + half) / (2 * half), (py + half) / (2 * half),
                      (half - px) / (2 * half), (half - py) / (2 * half)])
    return side + frac


def smooth_loop(values, sigma_samples):
    """Gaussian smoothing of a closed loop of values."""
    n = len(values)
    r = int(math.ceil(3 * sigma_samples))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma_samples) ** 2)
    k /= k.sum()
    padded = np.concatenate([values[-r:], values, values[:r]])
    return np.convolve(padded, k, mode="valid")[:n]


def loop_value_at(values, t):
    """Linear interpolation of a closed loop's per-point values at parameters t."""
    n = len(values)
    f = (np.asarray(t) / 4.0) * n
    i0 = np.floor(f).astype(np.int64) % n
    a = f - np.floor(f)
    return values[i0] * (1 - a) + values[(i0 + 1) % n] * a


def fade(d, length):
    s = np.clip(1.0 - np.asarray(d) / length, 0.0, 1.0)
    return s * s * (3 - 2 * s)


def build(gen: Path = GEN):
    playable = Playable(gen)
    _, levels = distant_grids.load_levels(gen)
    by_cell = {cell: (n, h, w) for cell, n, h, w in levels}
    grid = ground_cover.Grid.load(gen)
    layers_tex, cover_tex = ground_cover.build(grid)
    ground = Ground(playable, layers_tex, cover_tex, grid)
    _, (ring_cell, _, ring_lc), _ = distant_grids.load_landcover(gen)
    nclass = max(grid.class_ids.values()) + 1
    tables = {cell: fit_class_tables(ground, cell, nclass) for cell, _, _ in RINGS}
    half = playable.half
    ref = playable.ref
    b = MeshBuilder()

    # Rim: the playable edge, every RIM_STEP_M.
    rim_xy, rim_t = square_loop(half, RIM_STEP_M)
    rr, rc = playable.index(rim_xy[:, 0], rim_xy[:, 1])
    rim_z = playable.elev(rr, rc)
    level = playable.lake_level(rim_xy[:, 0], rim_xy[:, 1])
    rim_z = np.where(np.isnan(level), rim_z, np.maximum(rim_z, np.nan_to_num(level)))
    rim_n = playable.normals(rim_xy[:, 0], rim_xy[:, 1])
    # The class cells along the edge (each 10 m cell's centre is 5 m inside), smoothed a little.
    rim_cov = ground.at(rim_xy[:, 0], rim_xy[:, 1])
    rim_cov = np.stack([smooth_loop(rim_cov[:, k], RIM_SMOOTH_M / RIM_STEP_M) for k in range(len(CHANNELS))], 1)
    rim_water = (~np.isnan(level)).astype(np.float64)
    rim_ids = b.add(np.column_stack([rim_xy * 100, (rim_z - ref) * 100]), rim_n, rim_cov, rim_water)

    # Under the landscape: the curtain, then the apron (see CURTAIN_M).
    reach = int(round(APRON_REACH_M / playable.quad))

    def below_landscape(xy):
        r0, c0 = playable.index(xy[:, 0], xy[:, 1])
        zmin = np.full(len(xy), np.inf)
        for dr in range(-reach, reach + 1):
            for dc in range(-reach, reach + 1):
                zmin = np.minimum(zmin, playable.elev(np.clip(r0 + dr, 0, playable.n - 1),
                                                      np.clip(c0 + dc, 0, playable.n - 1)))
        return zmin - APRON_DROP_M

    cu_xy, cu_index = inset_loop(rim_xy, rim_t, CURTAIN_M, half)
    if len(cu_xy) != len(rim_xy):
        raise RuntimeError("the curtain loop lost points")
    up = np.tile([0.0, 0.0, 1.0], (len(cu_xy), 1))
    cu_ids = b.add(np.column_stack([cu_xy * 100, (below_landscape(cu_xy) - ref) * 100]), up,
                   ground.at(cu_xy[:, 0], cu_xy[:, 1]), np.zeros(len(cu_xy)))
    strip(b, rim_ids, cu_ids, cu_index)
    ap_xy, ap_index = inset_loop(rim_xy, rim_t, APRON_M, half)
    up = np.tile([0.0, 0.0, 1.0], (len(ap_xy), 1))
    ap_ids = b.add(np.column_stack([ap_xy * 100, (below_landscape(ap_xy) - ref) * 100]), up,
                   ground.at(ap_xy[:, 0], ap_xy[:, 1]), np.zeros(len(ap_xy)))
    strip(b, cu_ids, ap_ids, ap_index)

    # Height correction along the rim: playable minus the 100 m data, smoothed along the edge.
    n0, h0, _ = by_cell[RINGS[0][0]]
    rim_coarse = sample_level(h0, n0, RINGS[0][0], rim_xy[:, 0], rim_xy[:, 1])
    delta = smooth_loop(rim_z - rim_coarse, DELTA_SMOOTH_M / RIM_STEP_M)
    residual = rim_z - rim_coarse - delta
    rim_cov_smooth = np.stack([smooth_loop(rim_cov[:, k], 100.0 / RIM_STEP_M) for k in range(len(CHANNELS))], 1)

    prev_ids, prev_t = rim_ids, rim_t
    stats = []
    for cell, inner, outer in RINGS:
        n, h, w = by_cell[cell]
        c0 = (n - 1) / 2
        coord = (np.arange(n) - c0) * cell
        x, y = np.meshgrid(coord, coord)
        d_edge = np.hypot(np.maximum(np.abs(x) - half, 0), np.maximum(np.abs(y) - half, 0))
        t = rim_param(x, y, half)
        f = fade(d_edge, DELTA_FADE_M)
        elev = h + loop_value_at(delta, t) * f + loop_value_at(residual, t) * fade(np.maximum(d_edge - (RINGS[0][1] - half), 0.0), RESIDUAL_FADE_M)
        z = elev - ref - curvature_drop_m(x, y, half)
        gy, gx = np.gradient(z, cell)
        nrm = normalize(np.stack([-gx, -gy, np.ones_like(gx)], -1))
        shares = class_shares(ring_lc, ring_cell, cell, n, nclass)
        fitted = mix_classes(tables[cell], shares, elev, slope_deg(h, cell))
        rimv = np.stack([loop_value_at(rim_cov_smooth[:, k], t) for k in range(len(CHANNELS))], -1)
        fc = fade(d_edge, COVER_FADE_M)
        cov = fitted * (1 - fc[..., None]) + rimv * fc[..., None]

        qr, qc = ring_quads(n, cell, inner, outer)
        used = np.zeros((n, n), bool)
        for dr, dc in ((0, 0), (0, 1), (1, 0), (1, 1)):
            used[qr + dr, qc + dc] = True
        ur, uc = np.nonzero(used)
        ids = b.add(np.column_stack([x[ur, uc] * 100, y[ur, uc] * 100, z[ur, uc] * 100]),
                    nrm[ur, uc], cov[ur, uc], w[ur, uc])
        lattice = np.full((n, n), -1, np.int64)
        lattice[ur, uc] = ids
        a, bb, c, d = lattice[qr, qc], lattice[qr, qc + 1], lattice[qr + 1, qc], lattice[qr + 1, qc + 1]
        b.triangles(np.concatenate([np.stack([a, bb, d], 1), np.stack([a, d, c], 1)]))

        lr, lc = loop_lattice_index(n, cell, inner)
        _, lt = square_loop(inner, cell)
        stitch(b, prev_ids, prev_t, lattice[lr, lc], lt)
        orr, occ = loop_lattice_index(n, cell, outer)
        _, prev_t = square_loop(outer, cell)
        prev_ids = lattice[orr, occ]
        last = (elev[orr, occ], cell, outer, shares[orr, occ])
        stats.append((cell, inner, outer, len(qr)))

    # Skirt: past the data, out to beyond the horizon, the land goes on as a smooth plain:
    # the outer ring's heights, smoothed along it, settling to their mean.
    edge_elev, cell, outer, edge_shares = last
    smooth = smooth_loop(edge_elev, SKIRT_SMOOTH_M / cell)
    smooth_shares = np.stack([smooth_loop(edge_shares[:, k], SKIRT_SMOOTH_M / cell) for k in range(nclass)], -1)
    mean = float(edge_elev.mean())
    for skirt_half, step in SKIRT:
        pts, t = square_loop(skirt_half, step)
        elev = mean + (loop_value_at(smooth, t) - mean) * math.exp(-(skirt_half - outer) / SKIRT_SETTLE_M)
        z = elev - ref - curvature_drop_m(pts[:, 0], pts[:, 1], half)
        ox = np.sign(pts[:, 0]) * np.maximum(np.abs(pts[:, 0]) - half, 0)
        oy = np.sign(pts[:, 1]) * np.maximum(np.abs(pts[:, 1]) - half, 0)
        nrm = normalize(np.stack([ox / EARTH_RADIUS_M, oy / EARTH_RADIUS_M, np.ones(len(pts))], 1))
        sh = np.stack([loop_value_at(smooth_shares[:, k], t) for k in range(nclass)], -1)
        cov = mix_classes(tables[RINGS[-1][0]], sh, elev, np.zeros(len(pts)))
        ids = b.add(np.column_stack([pts * 100, z * 100]), nrm, cov, np.zeros(len(pts)))
        stitch(b, prev_ids, prev_t, ids, t)
        prev_ids, prev_t = ids, t

    mesh = b.finish()
    mesh["stats"] = stats
    mesh["delta"] = (float(np.abs(rim_z - rim_coarse).mean()), float(np.abs(delta).max()))
    mesh["rim"] = (rim_xy, rim_z)
    return mesh


def sample_level(h, n, cell, x, y):
    """Bilinear sample of a level grid at local points (m)."""
    c0 = (n - 1) / 2
    fc = np.asarray(x) / cell + c0
    fr = np.asarray(y) / cell + c0
    i0 = np.clip(np.floor(fr).astype(np.int64), 0, n - 2)
    j0 = np.clip(np.floor(fc).astype(np.int64), 0, n - 2)
    a, bb = fr - i0, fc - j0
    return ((h[i0, j0] * (1 - bb) + h[i0, j0 + 1] * bb) * (1 - a)
            + (h[i0 + 1, j0] * (1 - bb) + h[i0 + 1, j0 + 1] * bb) * a)


# --- the mesh's surface past the edge (WILD-24) ------------------------------------------

class Surface:
    """The distant mesh's own surface past the playable edge: the height of the triangle
    under a point, so what stands on the mesh (trees, rocks, ground cover past the edge) sits
    exactly on it. Only triangles with every vertex on or outside the playable square (not
    the curtain and apron under the landscape) and within reach_m of the square count."""

    def __init__(self, pos_cm, tris, half_m, reach_m, bucket_m=25.0):
        p = np.asarray(pos_cm, np.float64) / 100.0
        tris = np.asarray(tris, np.int64)
        out_v = np.abs(p[:, :2]).max(axis=1) >= half_m - 1e-3
        t = tris[out_v[tris].all(axis=1)]
        xy = p[t, :2]
        lo, hi = xy.min(axis=1), xy.max(axis=1)
        reach = half_m + reach_m
        keep = (lo[:, 0] <= reach) & (hi[:, 0] >= -reach) & (lo[:, 1] <= reach) & (hi[:, 1] >= -reach)
        self.tri = p[t[keep]]                                   # (T, 3, 3) metres
        lo, hi = lo[keep], hi[keep]
        self.half, self.reach, self.bucket = half_m, reach, bucket_m
        self.nb = int(math.ceil(2 * reach / bucket_m)) + 1
        b0 = np.clip(np.floor((lo + reach) / bucket_m).astype(np.int64), 0, self.nb - 1)
        b1 = np.clip(np.floor((hi + reach) / bucket_m).astype(np.int64), 0, self.nb - 1)
        nx, ny = b1[:, 0] - b0[:, 0] + 1, b1[:, 1] - b0[:, 1] + 1
        count = nx * ny
        tri_id = np.repeat(np.arange(len(count)), count)
        k = np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count)
        bx = b0[tri_id, 0] + k % nx[tri_id]
        by = b0[tri_id, 1] + k // nx[tri_id]
        bucket = by * self.nb + bx
        order = np.argsort(bucket, kind="stable")
        self.pairs = tri_id[order]
        self.start = np.searchsorted(bucket[order], np.arange(self.nb * self.nb + 1))

    def z_m(self, x_m, y_m):
        """Height (m, the mesh's Z) of the surface at points, nan where no triangle lies (inside
        the playable square or past the reach)."""
        x = np.asarray(x_m, np.float64).ravel()
        y = np.asarray(y_m, np.float64).ravel()
        out = np.full(x.shape, np.nan)
        bx = np.floor((x + self.reach) / self.bucket).astype(np.int64)
        by = np.floor((y + self.reach) / self.bucket).astype(np.int64)
        ok = (bx >= 0) & (by >= 0) & (bx < self.nb) & (by < self.nb)
        idx = np.nonzero(ok)[0]
        b = by[idx] * self.nb + bx[idx]
        first, n = self.start[b], self.start[b + 1] - self.start[b]
        for k in range(int(n.max(initial=0))):
            live = (n > k) & np.isnan(out[idx])
            if not live.any():
                break
            q = idx[live]
            t = self.tri[self.pairs[first[live] + k]]
            a, bb, c = t[:, 0], t[:, 1], t[:, 2]
            v0, v1 = bb[:, :2] - a[:, :2], c[:, :2] - a[:, :2]
            v2 = np.stack([x[q] - a[:, 0], y[q] - a[:, 1]], 1)
            den = v0[:, 0] * v1[:, 1] - v0[:, 1] * v1[:, 0]
            u = (v2[:, 0] * v1[:, 1] - v2[:, 1] * v1[:, 0]) / den
            v = (v0[:, 0] * v2[:, 1] - v0[:, 1] * v2[:, 0]) / den
            w = 1.0 - u - v
            eps = 1e-7
            hit = (u >= -eps) & (v >= -eps) & (w >= -eps)
            out[q[hit]] = (a[hit, 2] * w[hit] + bb[hit, 2] * u[hit] + c[hit, 2] * v[hit])
        return out.reshape(np.shape(x_m))


def load_surface(reach_m, path: Path = OUT_BIN, gen: Path = GEN):
    """Surface of the mesh in path (what the editor built), or of a fresh build() if the file
    is missing."""
    meta = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
    half = meta["size_m"] / 2
    if path.exists():
        vert, tris = read(path)
        return Surface(vert["p"].astype(np.float64), tris.astype(np.int64), half, reach_m)
    mesh = build(gen)
    return Surface(mesh["pos"], mesh["tris"], half, reach_m)


# The ground cover past the edge (WILD-24): grass, wildflowers and sagebrush grow there at run
# time (UWildernessEdgeCover) from strips of samples EDGE_COVER_STEP_M apart, out to
# EDGE_COVER_M past the edge (the sagebrush's end cull distance, build_ground.GRASS_KINDS: the
# player never stands past the edge, so nothing further can show). Each sample has the mesh's
# height and the terrain material's grass output there (build_ground.COVER_HLSL: the class
# cover, thinned on rock, snow and steep ground, patchy at 15 m) for the three kinds.
EDGE_COVER_M = 100.0
EDGE_COVER_STEP_M = 2.5
EDGE_COVER_BIN = OUT_DIR / "edge_cover.bin"
EC_MAGIC = b"WEC1"


def edge_cover_strips(half, width=EDGE_COVER_M, step=EDGE_COVER_STEP_M):
    """The four strips past the edge: (name, x0 m, y0 m, nx, ny), samples at x0 + i * step,
    y0 + j * step. North and south run the full width with the corners; west and east fill
    in between. Each includes the edge line itself."""
    across = int(round(width / step)) + 1
    full = int(round((2 * half + 2 * width) / step)) + 1
    side = int(round(2 * half / step)) + 1
    return [("north", -half - width, -half - width, full, across),
            ("south", -half - width, half, full, across),
            ("west", -half - width, -half, across, side),
            ("east", half, -half, across, side)]


def _bilinear_cells(values, origin, cell, x, y):
    """Bilinear sample of (n, n, ch) cell values (cell centres at origin + (k + 0.5) * cell),
    clamped at the edges, at points (m)."""
    n = values.shape[0]
    u = (np.asarray(x) - origin) / cell - 0.5
    v = (np.asarray(y) - origin) / cell - 0.5
    u0, v0 = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    fu, fv = (u - u0)[..., None], (v - v0)[..., None]
    c = lambda a: np.clip(a, 0, n - 1)  # noqa: E731
    return ((values[c(v0), c(u0)] * (1 - fu) + values[c(v0), c(u0 + 1)] * fu) * (1 - fv)
            + (values[c(v0 + 1), c(u0)] * (1 - fu) + values[c(v0 + 1), c(u0 + 1)] * fu) * fv)


def edge_cover(surface: Surface, gen: Path = GEN):
    """[(name, x0, y0, nx, ny, heights cm (ny, nx) float32, cover (ny, nx, 3) uint8)] for
    the strips of edge_cover_strips."""
    meta = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
    veg = json.loads((gen / "teton_vegetation.json").read_text(encoding="utf-8"))
    half, ref = meta["size_m"] / 2, meta["ref_elev_m"]
    ids = {c["name"]: c["id"] for c in veg["classes"]}
    _, _, (cell, origin, band) = distant_grids.load_landcover(gen)
    lut_cover = np.zeros((max(ids.values()) + 1, 3))
    lut_layers = np.zeros((max(ids.values()) + 1, 4))
    for name, v in ground_cover.COVER.items():
        lut_cover[ids[name]] = v
    for name, v in ground_cover.LAYERS.items():
        lut_layers[ids[name]] = v
    cover10 = ground_cover.blur(lut_cover[band], ground_cover.EDGE_BLUR_CELLS)
    cover10[band == ids["water"]] = 0.0
    layers10 = ground_cover.blur(lut_layers[band], ground_cover.EDGE_BLUR_CELLS)
    _, levels = distant_grids.load_levels(gen)
    wcell, wn, _, water = levels[0]
    out = []
    for name, x0, y0, nx, ny in edge_cover_strips(half):
        xs = x0 + np.arange(nx) * EDGE_COVER_STEP_M
        ys = y0 + np.arange(ny) * EDGE_COVER_STEP_M
        x, y = np.meshgrid(xs, ys)
        z = surface.z_m(x, y)
        if np.isnan(z).any():
            raise RuntimeError(f"{int(np.isnan(z).sum())} edge cover samples of the {name} strip are off the mesh")
        gy, gx = np.gradient(z, EDGE_COVER_STEP_M)
        flatness = 1.0 / np.sqrt(1.0 + gx * gx + gy * gy)
        elev = z + ref + curvature_drop_m(x, y, half)
        cov = _bilinear_cells(cover10, origin, cell, x, y)
        cls = _bilinear_cells(layers10, origin, cell, x, y)
        lake = sample_level(water, wn, wcell, x, y) > 0.01
        sat = lambda v: np.clip(v, 0.0, 1.0)  # noqa: E731
        macro = fbm(x / 450.0, y / 450.0, 4)
        mid = fbm(x / 40.0, y / 40.0, 4)
        steep = sat((1.0 - flatness - 0.30 + (mid - 0.5) * 0.15) / 0.12)
        alpine = sat((elev - (2950.0 + (macro - 0.5) * 300.0)) / 220.0)
        snow = np.maximum(sat((elev - (3050.0 + (macro - 0.5) * 450.0)) / 140.0), cls[..., 1])
        rock = sat(np.maximum(np.maximum(steep, alpine * 0.75), cls[..., 0] * (0.45 + 0.55 * mid)))
        bare = sat(1.0 - 4.0 * snow) * (1.0 - rock) * ~lake
        patch = sat(0.35 + fbm(x / 15.0, y / 15.0, 3))
        c = np.stack([cov[..., 0] * bare * patch, cov[..., 1] * bare * patch * patch,
                      cov[..., 2] * bare * (1.0 - steep)], -1)
        out.append((name, x0, y0, nx, ny, (z * 100.0).astype(np.float32),
                    np.clip(np.rint(c * 255.0), 0, 255).astype(np.uint8)))
    return out


def write_edge_cover(strips, half, path: Path = EDGE_COVER_BIN):
    """WEC1 file, little-endian: magic, map half-width (cm, float32), band width (cm), sample
    step (cm), strip count (uint32); per strip: origin x, y (cm, float32), nx, ny (uint32),
    then heights (ny * nx float32, cm, row by row) and cover (ny * nx * 3 bytes: grass,
    wildflowers, sagebrush, 0..255). UWildernessBuildLibrary::BuildEdgeCoverData reads it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(EC_MAGIC + struct.pack("<fffI", half * 100.0, EDGE_COVER_M * 100.0, EDGE_COVER_STEP_M * 100.0,
                                        len(strips)))
        for _, x0, y0, nx, ny, z, cov in strips:
            fh.write(struct.pack("<ffII", x0 * 100.0, y0 * 100.0, nx, ny))
            fh.write(np.ascontiguousarray(z, "<f4").tobytes())
            fh.write(np.ascontiguousarray(cov, np.uint8).tobytes())
    return path.stat().st_size


def read_edge_cover(path: Path = EDGE_COVER_BIN):
    data = path.read_bytes()
    if data[:4] != EC_MAGIC:
        raise RuntimeError(f"{path} is not an edge cover file")
    half, width, step, count = struct.unpack_from("<fffI", data, 4)
    off = 20
    strips = []
    for _ in range(count):
        x0, y0, nx, ny = struct.unpack_from("<ffII", data, off)
        off += 16
        z = np.frombuffer(data, "<f4", nx * ny, off).reshape(ny, nx)
        off += nx * ny * 4
        cov = np.frombuffer(data, np.uint8, nx * ny * 3, off).reshape(ny, nx, 3)
        off += nx * ny * 3
        strips.append((x0, y0, nx, ny, z, cov))
    if off != len(data):
        raise RuntimeError(f"{path}: {len(data) - off} bytes left over")
    return (half, width, step), strips


VERTEX = np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("g", "u1", 8)])


def write(mesh, path: Path = OUT_BIN):
    """WDM2 file, little-endian: magic, vertex count, triangle count; then per vertex
    position (3 x float32, cm), normal (3 x float32), 8 bytes (0..255): the first five
    CHANNELS (grass, dirt, rock, snow weights, forest share), lake share, grass cover, sage
    cover; then triangles (3 x uint32, Unreal's winding).
    UWildernessBuildLibrary::BuildDistantTerrainMesh reads it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    nv, nt = len(mesh["pos"]), len(mesh["tris"])
    vert = np.zeros(nv, dtype=VERTEX)
    vert["p"] = mesh["pos"]
    vert["n"] = mesh["nrm"]
    vert["g"][:, :5] = np.rint(mesh["col"][:, :5] * 255)
    vert["g"][:, 5] = np.rint(mesh["water"] * 255)
    vert["g"][:, 6:8] = np.rint(mesh["col"][:, 5:7] * 255)
    with open(path, "wb") as fh:
        fh.write(MAGIC + struct.pack("<II", nv, nt))
        fh.write(vert.tobytes())
        fh.write(mesh["tris"].astype("<u4").tobytes())
    return nv, nt


def read(path: Path = OUT_BIN):
    data = path.read_bytes()
    if data[:4] != MAGIC:
        raise RuntimeError(f"{path} is not a distant mesh file")
    nv, nt = struct.unpack_from("<II", data, 4)
    vert = np.frombuffer(data, dtype=VERTEX, count=nv, offset=12)
    tris = np.frombuffer(data, dtype="<u4", count=nt * 3, offset=12 + nv * VERTEX.itemsize).reshape(nt, 3)
    return vert, tris


def main():
    mesh = build()
    nv, nt = write(mesh)
    half = mesh["rim"][0][:, 0].max()
    surface = Surface(mesh["pos"], mesh["tris"], half, EDGE_COVER_M + 10.0)
    size = write_edge_cover(edge_cover(surface), half)
    print(f"Wilderness distant: wrote {EDGE_COVER_BIN} ({size / 1e6:.1f} MB of ground cover past the edge)")
    for cell, inner, outer, quads in mesh["stats"]:
        print(f"ring {cell:.0f} m cells, {inner / 1000:.1f}-{outer / 1000:.1f} km: {quads} quads")
    print(f"rim: mean |playable - 100 m data| {mesh['delta'][0]:.1f} m, largest smoothed correction {mesh['delta'][1]:.1f} m")
    print(f"Wilderness distant: wrote {OUT_BIN} ({nv} vertices, {nt} triangles, "
          f"{OUT_BIN.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
