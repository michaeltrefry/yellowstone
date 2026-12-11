"""Where the forests and rocks go (WILD-6): turns the vegetation class map, the terrain's
slope and height and the lake outlines into instance lists, one record per tree or rock.

Plain Python with numpy and Pillow (system python3 or Tools/.venv). Unreal's Python has
no numpy, so this runs before the editor: Tools/build_nature.sh (or build_tetons.sh) runs
    python3 Tools/nature_placement.py
which writes Saved/Nature/placement.bin and placement.json; Tools/build_nature.py then
reads them in the editor and builds the instanced meshes. With --check-lakes it instead
counts the built map's instances inside the lake outlines (Tools/check_nature.sh). The output is deterministic
(fixed seed), so a rerun gives the same forest.

Rules (SourceData/generated/teton_vegetation.json classes; all densities per hectare):
  lodgepole_pine    lodgepole cells; thinner on steep ground
  engelmann_spruce  spruce_fir cells; denser on north-facing slopes, thinning above
                    2950 m to sparse krummholz-like stands near 3250 m
  aspen             aspen cells, in clumps (groves); aspen_young saplings under and
                    around them
  understory        a few saplings under the pines and spruces (no collision)
  boulders          bare_rock cells below 45 degrees, and a scattering in every land class
  cliff_rock        bare_rock cells steeper than 30 degrees, tilted to the slope
  scree             cells of 15-42 degrees within 40 m of a cliff (over 45 degrees)
Nothing goes on water cells (outside the lake outlines they are bare shore: the Snake
River and ponds, where the terrain has no water) or on snow, and nothing inside a lake
outline (trees also keep TREE_SHORE_MARGIN_M from it).

Positions come from a jittered grid per kind (one candidate per spacing x spacing square,
kept with a probability), which spaces trees naturally without trunks touching. Each
candidate reads the class map at a point up to EDGE_BLUR_M away, so stand edges are
ragged rather than 10 m stairs. Low-frequency noise makes stands patchy and aspen grow
in groves.

Record fields (placement.bin is FIELDS as little-endian float32, kind-major; the JSON
says how many records each kind and role has):
  x, y        world cm
  qx..qw      rotation quaternion (trees: yaw only; rocks: yaw, then tilted to the terrain)
  scale       uniform scale
  sink        fraction of the mesh's height pushed below the ground
  variant     0..1, picks the mesh among the kind's present meshes
  role        0 = full-size (blocks if the kind has collision), 1 = sapling (never blocks)

Past the edge (WILD-24): the same rules run again over the band of land cover around the
map (SourceData/generated/teton_distant_landcover_band.png, BAND_M wide; heights from the
distant terrain mesh's own surface, Tools/distant_mesh.py), with their own seed, and keep
what lies past the edge: trees across the whole band, thinning out over its last
TREE_FADE_M (where the distant mesh's canopy colour takes over, build_distant.py), and
only what can be seen from inside the map of the rest (rocks and young aspen within their
draw distance of the edge, saplings within SAPLING_REACH_M). Nothing stands on water: the
band's water class, or a lake on the distant height data. These go to
Saved/Nature/placement_band.bin with one more field, z: the ground height (world cm) on the
distant mesh, since there is no landscape there to stand on (build_nature.py).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "SourceData/generated"
OUT_DIR = ROOT / "Saved/Nature"
SEED = 6

FIELDS = ("x", "y", "qx", "qy", "qz", "qw", "scale", "sink", "variant", "role")
KINDS = ("lodgepole_pine", "engelmann_spruce", "aspen", "aspen_young", "boulders", "scree", "cliff_rock")
ROLE_FULL, ROLE_SAPLING = 0, 1

EDGE_BLUR_M = 6.0
TREE_SHORE_MARGIN_M = 4.0
LAKE_RASTER_M = 2.5

# Densities, per hectare, and sizes. "spacing" is the jittered-grid step (m): at most one
# instance per spacing^2, so the density is keep / spacing^2 * 10000.
RULES = {
    "lodgepole_pine": dict(spacing=6.0, keep=0.70, scale=(0.80, 1.25), sink=0.0),
    "engelmann_spruce": dict(spacing=7.0, keep=0.70, scale=(1.0, 1.45), sink=0.0),
    "aspen": dict(spacing=6.5, keep=0.75, scale=(0.50, 0.75), sink=0.0),
    "aspen_young": dict(spacing=5.0, keep=0.30, scale=(0.70, 1.30), sink=0.0),
    "understory": dict(spacing=14.0, keep=0.35, scale=(0.70, 1.30), sink=0.0),
    "boulders": dict(spacing=22.0, keep=0.55, scale=(1.0, 3.5), sink=0.15),
    "boulders_scatter": dict(spacing=60.0, keep=0.20, scale=(1.0, 2.5), sink=0.2),
    "cliff_rock": dict(spacing=45.0, keep=0.55, scale=(0.6, 1.8), sink=0.30),
    "scree": dict(spacing=6.0, keep=0.40, scale=(1.5, 4.0), sink=0.25),
}


class Inputs:
    """The class map, terrain height at class-cell centres, and the lake outlines."""

    def __init__(self, classes, elev_m, lakes, class_ids, cell_cm, origin_cm):
        self.classes = np.asarray(classes)
        self.cells = self.classes.shape[0]
        if self.classes.shape != (self.cells, self.cells) or np.shape(elev_m) != self.classes.shape:
            raise ValueError(f"class map {self.classes.shape} and heights {np.shape(elev_m)} must be the same square")
        self.elev_m = np.asarray(elev_m, dtype=np.float64)
        self.lakes = [np.asarray(lake, dtype=np.float64) for lake in lakes]
        self.class_ids = dict(class_ids)
        self.cell_cm = float(cell_cm)
        self.origin_cm = tuple(origin_cm)
        self.size_cm = self.cells * self.cell_cm
        # Cells near cliffs (cliff_zone), if given; place() works it out otherwise.
        self.zone = None
        self._terrain_fields()

    @classmethod
    def load(cls, gen: Path = GEN):
        """From SourceData/generated: teton_vegetation.png/.json and the heightmap."""
        terrain = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
        veg = json.loads((gen / "teton_vegetation.json").read_text(encoding="utf-8"))
        grid = veg["grid"]
        classes = np.asarray(Image.open(gen / "teton_vegetation.png"))
        n, q, cells = terrain["verts"], grid["cell_quads"], grid["cells"]
        raw = np.fromfile(gen / terrain["heightmap"], dtype="<u2").reshape(n, n)
        centre = raw[q // 2::q, q // 2::q][:cells, :cells].astype(np.float64)
        elev = terrain["zmin_m"] + centre / 65535.0 * (terrain["zmax_m"] - terrain["zmin_m"])
        return cls(classes, elev, [lake["outline_cm"] for lake in terrain["lakes"]],
                   {c["name"]: c["id"] for c in veg["classes"]}, grid["cell_m"] * 100.0, grid["origin_cm"])

    def _terrain_fields(self):
        # Unreal +X east (columns), +Y south (rows). Normal = (-dz/dx, -dz/dy, 1), normalised.
        gy, gx = np.gradient(self.elev_m, self.cell_cm / 100.0)
        norm = np.sqrt(gx * gx + gy * gy + 1.0)
        self.normal = np.stack([-gx / norm, -gy / norm, 1.0 / norm], axis=-1)
        self.slope_deg = np.degrees(np.arctan(np.hypot(gx, gy)))
        flat = np.hypot(self.normal[..., 0], self.normal[..., 1])
        # 1 where the ground faces north (-Y), -1 south, 0 on flat ground or east/west.
        self.northness = np.where(flat > 1e-6, -self.normal[..., 1] / np.maximum(flat, 1e-6), 0.0)

    def cell_index(self, x_cm, y_cm):
        """(row, col) of the class cell under each point, clipped to the map."""
        col = np.floor((np.asarray(x_cm) - self.origin_cm[0]) / self.cell_cm).astype(np.int64)
        row = np.floor((np.asarray(y_cm) - self.origin_cm[1]) / self.cell_cm).astype(np.int64)
        return np.clip(row, 0, self.cells - 1), np.clip(col, 0, self.cells - 1)

    def class_at(self, x_cm, y_cm):
        row, col = self.cell_index(x_cm, y_cm)
        return self.classes[row, col]


# --- geometry -------------------------------------------------------------------------

def point_in_polygon(x, y, poly):
    """Even-odd test of each point (x, y arrays) against one closed polygon (N x 2)."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    inside = np.zeros(x.shape, dtype=bool)
    x1, y1 = poly[:, 0], poly[:, 1]
    x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    for i in range(len(poly)):
        if y1[i] == y2[i]:
            continue
        crosses = (y1[i] > y) != (y2[i] > y)
        xi = x1[i] + (y - y1[i]) * (x2[i] - x1[i]) / (y2[i] - y1[i])
        inside ^= crosses & (x < xi)
    return inside


def in_any_lake(x, y, lakes):
    """True for each point inside any lake outline (bounding-box prefilter, exact test)."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    hit = np.zeros(x.shape, dtype=bool)
    for poly in lakes:
        lo, hi = poly.min(axis=0), poly.max(axis=0)
        near = (x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1]) & ~hit
        if near.any():
            idx = np.nonzero(near)[0]
            hit[idx] = point_in_polygon(x[idx], y[idx], poly)
    return hit


def lake_margin_mask(inputs: Inputs, margin_m: float):
    """Raster (LAKE_RASTER_M cells over the map) of lake outlines grown by margin_m."""
    n = int(round(inputs.size_cm / (LAKE_RASTER_M * 100)))
    if not inputs.lakes:
        return np.zeros((n, n), bool)
    img = Image.new("L", (n, n), 0)
    draw = ImageDraw.Draw(img)
    scale = 1.0 / (LAKE_RASTER_M * 100)
    for poly in inputs.lakes:
        pts = [((px - inputs.origin_cm[0]) * scale, (py - inputs.origin_cm[1]) * scale) for px, py in poly]
        draw.polygon(pts, fill=255, outline=255)
    grow = int(math.ceil(margin_m / LAKE_RASTER_M))
    if grow > 0:
        img = img.filter(ImageFilter.MaxFilter(2 * grow + 1))
    return np.asarray(img) > 0


def mask_at(mask, inputs: Inputs, x, y):
    n = mask.shape[0]
    c = np.clip(((x - inputs.origin_cm[0]) / (LAKE_RASTER_M * 100)).astype(np.int64), 0, n - 1)
    r = np.clip(((y - inputs.origin_cm[1]) / (LAKE_RASTER_M * 100)).astype(np.int64), 0, n - 1)
    return mask[r, c]


def yaw_quats(yaw_rad):
    """Quaternions (N x 4, x y z w) for rotations about +Z."""
    h = np.asarray(yaw_rad) * 0.5
    z = np.zeros_like(h)
    return np.stack([z, z, np.sin(h), np.cos(h)], axis=-1)


def tilt_quats(normals, yaw_rad):
    """Yaw about +Z, then the rotation taking +Z to each unit normal (N x 3)."""
    n = np.asarray(normals, dtype=np.float64)
    # Axis Z x n = (-ny, nx, 0); angle acos(nz).
    ax, ay = -n[:, 1], n[:, 0]
    s = np.hypot(ax, ay)
    angle = np.arccos(np.clip(n[:, 2], -1.0, 1.0))
    safe = np.where(s > 1e-9, s, 1.0)
    sh = np.sin(angle * 0.5)
    tilt = np.stack([ax / safe * sh * (s > 1e-9), ay / safe * sh * (s > 1e-9), np.zeros_like(s), np.cos(angle * 0.5)], axis=-1)
    return quat_mul(tilt, yaw_quats(yaw_rad))


def quat_mul(a, b):
    """Hamilton product a * b (apply b, then a), arrays of x y z w."""
    ax, ay, az, aw = np.moveaxis(a, -1, 0)
    bx, by, bz, bw = np.moveaxis(b, -1, 0)
    return np.stack([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ], axis=-1)


def rotate(q, v):
    """Rotate vectors v (N x 3) by quaternions q (N x 4), as FQuat::RotateVector does."""
    u = q[..., :3]
    w = q[..., 3:4]
    t = 2.0 * np.cross(u, v)
    return v + w * t + np.cross(u, t)


# --- sampling -------------------------------------------------------------------------

def jittered_grid(spacing_m, rng, inputs: Inputs):
    """One random point in every spacing x spacing square of the map (world cm). The squares
    cover the whole map; points of the last row and column that fall past its edge are dropped."""
    step = spacing_m * 100.0
    n = int(np.ceil(inputs.size_cm / step))
    gx, gy = np.meshgrid(np.arange(n, dtype=np.float64), np.arange(n, dtype=np.float64))
    x = inputs.origin_cm[0] + (gx.ravel() + rng.random(n * n)) * step
    y = inputs.origin_cm[1] + (gy.ravel() + rng.random(n * n)) * step
    inside = (x < inputs.origin_cm[0] + inputs.size_cm) & (y < inputs.origin_cm[1] + inputs.size_cm)
    return x[inside], y[inside]


def value_noise(x, y, wavelength_m, rng, inputs: Inputs):
    """Smooth 0..1 noise with features about wavelength_m across, at points (world cm)."""
    step = wavelength_m * 100.0
    n = int(inputs.size_cm // step) + 3
    grid = rng.random((n, n))
    fx = (np.asarray(x) - inputs.origin_cm[0]) / step
    fy = (np.asarray(y) - inputs.origin_cm[1]) / step
    i, j = np.clip(np.floor(fx).astype(np.int64), 0, n - 2), np.clip(np.floor(fy).astype(np.int64), 0, n - 2)
    tx, ty = fx - i, fy - j
    tx, ty = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty)
    a = grid[j, i] * (1 - tx) + grid[j, i + 1] * tx
    b = grid[j + 1, i] * (1 - tx) + grid[j + 1, i + 1] * tx
    return a * (1 - ty) + b * ty


def blurred_cells(x, y, rng, inputs: Inputs):
    """Class-map cell of each point, read up to EDGE_BLUR_M away so stand edges are ragged."""
    r = EDGE_BLUR_M * 100.0
    return inputs.cell_index(x + rng.uniform(-r, r, x.shape), y + rng.uniform(-r, r, y.shape))


def candidates(rule, rng, inputs: Inputs):
    x, y = jittered_grid(rule["spacing"], rng, inputs)
    keep = rng.random(x.shape) < rule["keep"]
    return x[keep], y[keep]


def cliff_zone(inputs: Inputs, cliff_deg=45.0, reach_m=40.0):
    """Cells within reach_m of a cliff cell (steeper than cliff_deg), the cliff cells included
    (the callers' own slope limits keep scree off the cliffs themselves)."""
    cliffs = Image.fromarray(((inputs.slope_deg > cliff_deg) * 255).astype(np.uint8))
    grow = int(round(reach_m / (inputs.cell_cm / 100.0)))
    near = np.asarray(cliffs.filter(ImageFilter.MaxFilter(2 * grow + 1))) > 0
    return near


def records(x, y, quats, scale, sink, variant, role):
    out = np.empty((len(x), len(FIELDS)), dtype=np.float32)
    out[:, 0], out[:, 1] = x, y
    out[:, 2:6] = quats
    out[:, 6], out[:, 7], out[:, 8], out[:, 9] = scale, sink, variant, role
    return out


def finish(x, y, rule, rng, role, tilt_normals=None):
    """Random rotation, scale and variant for points already chosen."""
    yaw = rng.uniform(0.0, 2.0 * math.pi, x.shape)
    quats = yaw_quats(yaw) if tilt_normals is None else tilt_quats(tilt_normals, yaw)
    lo, hi = rule["scale"]
    u = rng.random(x.shape)
    # Rocks: many small, few large; trees: even spread.
    scale = lo + (hi - lo) * (u * u if rule["sink"] > 0 else u)
    return records(x, y, quats, scale, np.full(x.shape, rule["sink"]), rng.random(x.shape), np.full(x.shape, role))


def place(inputs: Inputs, seed=SEED, density=1.0):
    """{kind: float32 records (N x len(FIELDS))}. density scales every kind's count (tests)."""
    rng = np.random.default_rng(seed)
    ids = inputs.class_ids
    tree_margin = lake_margin_mask(inputs, TREE_SHORE_MARGIN_M)
    out = {}

    def pick(name, test, role=ROLE_FULL, tilt=False, margin=None, rule_name=None, kind=None):
        rule = dict(RULES[rule_name or name])
        rule["keep"] *= density
        x, y = candidates(rule, rng, inputs)
        r, c = blurred_cells(x, y, rng, inputs)
        p = test(x, y, r, c)
        ok = rng.random(x.shape) < p
        x, y, r, c = x[ok], y[ok], r[ok], c[ok]
        ok = ~mask_at(margin, inputs, x, y) if margin is not None else np.ones(x.shape, bool)
        x, y, r, c = x[ok], y[ok], r[ok], c[ok]
        ok = ~in_any_lake(x, y, inputs.lakes)
        x, y, r, c = x[ok], y[ok], r[ok], c[ok]
        rec = finish(x, y, rule, rng, role, inputs.normal[r, c] if tilt else None)
        key = kind or name
        out[key] = np.concatenate([out[key], rec]) if key in out else rec

    slope, elev, north = inputs.slope_deg, inputs.elev_m, inputs.northness
    cls = inputs.classes

    def lodgepole(x, y, r, c):
        patch = 0.55 + 0.9 * value_noise(x, y, 120.0, rng, inputs)
        steep = np.clip((40.0 - slope[r, c]) / 15.0, 0.0, 1.0)
        return (cls[r, c] == ids["lodgepole_pine"]) * np.clip(patch, 0, 1) * steep

    def spruce(x, y, r, c):
        aspect = 0.75 + 0.25 * north[r, c] * np.clip(slope[r, c] / 15.0, 0.0, 1.0)
        high = np.clip(1.0 - (elev[r, c] - 2950.0) / 300.0 * 0.85, 0.15, 1.0)
        steep = np.clip((50.0 - slope[r, c]) / 15.0, 0.0, 1.0)
        patch = 0.6 + 0.8 * value_noise(x, y, 150.0, rng, inputs)
        return (cls[r, c] == ids["spruce_fir"]) * aspect * high * steep * np.clip(patch, 0, 1)

    def aspen(x, y, r, c):
        grove = np.clip((value_noise(x, y, 60.0, rng, inputs) - 0.25) * 2.5, 0.0, 1.0)
        return (cls[r, c] == ids["aspen"]) * grove

    def aspen_young(x, y, r, c):
        rr, cc = np.clip(r, 1, inputs.cells - 2), np.clip(c, 1, inputs.cells - 2)
        fringe = np.zeros(r.shape, bool)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                fringe |= cls[rr + dr, cc + dc] == ids["aspen"]
        land = np.isin(cls[r, c], [ids["aspen"], ids["meadow"], ids["sagebrush"]])
        return fringe * land * 1.0

    def understory(cid):
        return lambda x, y, r, c: (cls[r, c] == cid) * np.clip((35.0 - slope[r, c]) / 10.0, 0.0, 1.0)

    def boulders(x, y, r, c):
        return (cls[r, c] == ids["bare_rock"]) * (slope[r, c] < 45.0)

    def boulders_scatter(x, y, r, c):
        land = ~np.isin(cls[r, c], [ids["water"], ids["snow"], ids["bare_rock"]])
        return land * 1.0

    def cliff_rock(x, y, r, c):
        return (cls[r, c] == ids["bare_rock"]) * (slope[r, c] > 30.0)

    zone = cliff_zone(inputs) if inputs.zone is None else inputs.zone

    def scree(x, y, r, c):
        s = slope[r, c]
        ground = np.isin(cls[r, c], [ids["bare_rock"], ids["meadow"], ids["sagebrush"]])
        return ground * zone[r, c] * (s > 15.0) * (s < 42.0)

    pick("lodgepole_pine", lodgepole, margin=tree_margin)
    pick("engelmann_spruce", spruce, margin=tree_margin)
    pick("aspen", aspen, margin=tree_margin)
    pick("aspen_young", aspen_young, role=ROLE_SAPLING, margin=tree_margin)
    pick("understory", understory(ids["lodgepole_pine"]), role=ROLE_SAPLING, margin=tree_margin, kind="lodgepole_pine")
    pick("understory", understory(ids["spruce_fir"]), role=ROLE_SAPLING, margin=tree_margin, kind="engelmann_spruce")
    pick("boulders", boulders, tilt=True)
    pick("boulders_scatter", boulders_scatter, tilt=True, kind="boulders")
    pick("cliff_rock", cliff_rock, tilt=True)
    pick("scree", scree, tilt=True)
    return {k: out.get(k, np.empty((0, len(FIELDS)), np.float32)) for k in KINDS}


# --- past the edge (WILD-24) -----------------------------------------------------------

BAND_SEED = 24
BAND_FIELDS = FIELDS + ("z",)
# The band of trees past the edge (m): the land cover band's width (prepare_landcover.BAND_M,
# two nature cells), and the stretch at its end over which the trees thin out to none.
# build_distant.py fades the distant mesh's canopy colour in over the same stretch.
BAND_M = 2540.0
TREE_FADE_M = 800.0
# How far past the edge each kind can be seen from inside the map (its draw distance,
# build_nature.KIND_SETTINGS cull_m; saplings build_nature.SAPLING_END_M).
BAND_REACH_M = {"aspen_young": 400.0, "boulders": 300.0, "scree": 120.0, "cliff_rock": 600.0}
SAPLING_REACH_M = 35.0
# Nothing where the distant height data has more than this share of lake.
BAND_WATER_MAX = 0.1
# Past the edge the slope is the edge cell's out to SLOPE_CARRY_M (past the scree's reach),
# then gives way to the distant mesh's over SLOPE_FADE_M.
SLOPE_CARRY_M = 150.0
SLOPE_FADE_M = 100.0


def band_inputs(surface, gen: Path = GEN, inner: Inputs | None = None):
    """Inputs over the land cover band (the playable map and BAND_M around it): its classes,
    and heights from the playable map inside and from surface (a distant_mesh.Surface)
    outside, at the class cells' centres."""
    import distant_grids
    terrain = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
    _, _, (cell, origin, band) = distant_grids.load_landcover(gen)
    inner = inner or Inputs.load(gen)
    n = band.shape[0]
    pad = (n - inner.cells) // 2
    if pad * 2 + inner.cells != n or abs(origin * 100.0 + pad * inner.cell_cm - inner.origin_cm[0]) > 1.0:
        raise ValueError("the land cover band is not the playable class grid extended evenly")
    import distant_mesh
    c = origin + (np.arange(n) + 0.5) * cell
    x, y = np.meshgrid(c, c)
    half = inner.size_cm / 200.0
    # The true elevation: the mesh sits lower by the Earth's curvature outside the square.
    elev = surface.z_m(x, y) + terrain["ref_elev_m"] + distant_mesh.curvature_drop_m(x, y, half)
    elev[pad:pad + inner.cells, pad:pad + inner.cells] = inner.elev_m
    if np.isnan(elev).any():
        raise ValueError(f"{int(np.isnan(elev).sum())} band cells are off the distant mesh")
    out = Inputs(band, elev, [], inner.class_ids, cell * 100.0, (origin * 100.0, origin * 100.0))
    # The mesh's 100 m triangles are smoother than the 10 m heights, so few cells past the edge
    # are steep enough for cliffs and scree. The edge cells' slopes carry outward instead, out
    # to SLOPE_CARRY_M, then give way to the mesh's over SLOPE_FADE_M.
    idx = np.clip(np.arange(n) - pad, 0, inner.cells - 1)
    carried = inner.slope_deg[idx[:, None], idx[None, :]]
    d = np.maximum(np.abs(x), np.abs(y)) - half
    w = np.clip((SLOPE_CARRY_M + SLOPE_FADE_M - d) / SLOPE_FADE_M, 0.0, 1.0)
    out.slope_deg = np.where(d > 0.0, w * carried + (1.0 - w) * out.slope_deg, out.slope_deg)
    # Likewise which cells are near cliffs (the scree's ground), out to SLOPE_CARRY_M.
    zone = cliff_zone(inner)[idx[:, None], idx[None, :]]
    out.zone = np.where((d > 0.0) & (d <= SLOPE_CARRY_M), zone, cliff_zone(out))
    return out


def place_band(surface, half_m, water=None, gen: Path = GEN, inputs: Inputs | None = None, density=1.0):
    """{kind: float32 records (N x len(BAND_FIELDS))} past the playable edge (half_m from the
    centre). water(x m, y m) -> lake share of the distant height data, or None."""
    inputs = inputs or band_inputs(surface, gen)
    rng = np.random.default_rng(BAND_SEED + 1)
    out = {}
    for kind, rec in place(inputs, seed=BAND_SEED, density=density).items():
        x, y = rec[:, 0].astype(np.float64) / 100.0, rec[:, 1].astype(np.float64) / 100.0
        d = np.maximum(np.abs(x), np.abs(y)) - half_m
        sapling = rec[:, FIELDS.index("role")] == ROLE_SAPLING
        keep = d >= 0.0
        if kind in BAND_REACH_M:
            keep &= d < BAND_REACH_M[kind]
        else:
            keep &= np.where(sapling, d < SAPLING_REACH_M, rng.random(len(d)) < np.clip((BAND_M - d) / TREE_FADE_M, 0, 1))
        if water is not None:
            keep &= water(x, y) <= BAND_WATER_MAX
        rec, x, y = rec[keep], x[keep], y[keep]
        z = surface.z_m(x, y) * 100.0
        ok = ~np.isnan(z)
        out[kind] = np.concatenate([rec[ok], z[ok, None].astype(np.float32)], axis=1)
    return out


def write(placement, out_dir: Path = OUT_DIR, stem="placement", fields=FIELDS, seed=SEED):
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {"fields": list(fields), "seed": seed, "kinds": []}
    with open(out_dir / f"{stem}.bin", "wb") as fh:
        for kind in KINDS:
            rec = placement[kind]
            role = rec[:, FIELDS.index("role")]
            meta["kinds"].append({"name": kind, "count": int(len(rec)),
                                  "saplings": int((role == ROLE_SAPLING).sum())})
            fh.write(np.ascontiguousarray(rec, dtype="<f4").tobytes())
    (out_dir / f"{stem}.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return meta


def check_lakes(out_dir: Path = OUT_DIR, gen: Path = GEN):
    """Count the instances of a built map (dumped by Tools/check_nature.py) inside any lake
    outline; returns the total."""
    terrain = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
    lakes = [np.asarray(lake["outline_cm"], dtype=np.float64) for lake in terrain["lakes"]]
    index = json.loads((out_dir / "check_instances.json").read_text(encoding="utf-8"))
    xy = np.fromfile(out_dir / "check_instances.bin", dtype="<f4").reshape(-1, 2).astype(np.float64)
    if len(xy) != sum(g["count"] for g in index):
        raise ValueError("check_instances.bin does not match its .json; rerun Tools/check_nature.sh")
    per_kind, start = {}, 0
    for g in index:
        part = xy[start:start + g["count"]]
        start += g["count"]
        n = int(in_any_lake(part[:, 0], part[:, 1], lakes).sum())
        total = per_kind.get(g["kind"], (0, 0))
        per_kind[g["kind"]] = (total[0] + n, total[1] + g["count"])
    for kind, (n, of) in sorted(per_kind.items()):
        print(f"Wilderness lake check: {kind}: {n} of {of} instances inside a lake outline")
    total = sum(n for n, _ in per_kind.values())
    print(f"Wilderness lake check: {total} instances inside the {len(lakes)} lake outlines")
    return total


def main():
    parser = argparse.ArgumentParser(description="Place the forests and rocks (WILD-6): write "
                                     "Saved/Nature/placement.bin, or check a built map's instances.")
    parser.add_argument("density", nargs="?", type=float, default=1.0,
                        help="multiply every kind's density by this (default 1)")
    parser.add_argument("--check-lakes", action="store_true",
                        help="count the instances in Saved/Nature/check_instances.bin (written by "
                             "Tools/check_nature.sh) inside lake outlines; exit 1 if any")
    args = parser.parse_args()
    if args.check_lakes:
        sys.exit(1 if check_lakes() else 0)
    density = args.density
    inputs = Inputs.load()
    placement = place(inputs, density=density)
    meta = write(placement)
    for k in meta["kinds"]:
        print(f"Wilderness placement: {k['name']} {k['count']} ({k['saplings']} saplings)")
    print(f"Wilderness placement: wrote {OUT_DIR / 'placement.bin'}")

    import distant_grids
    import distant_mesh
    half = inputs.size_cm / 200.0
    surface = distant_mesh.load_surface(BAND_M + 50.0)
    _, levels = distant_grids.load_levels()
    wcell, wn, _, wgrid = levels[0]
    band = place_band(surface, half, lambda x, y: distant_mesh.sample_level(wgrid, wn, wcell, x, y),
                      inputs=band_inputs(surface, inner=inputs), density=density)
    meta = write(band, stem="placement_band", fields=BAND_FIELDS, seed=BAND_SEED)
    for k in meta["kinds"]:
        print(f"Wilderness placement past the edge: {k['name']} {k['count']} ({k['saplings']} saplings)")
    print(f"Wilderness placement: wrote {OUT_DIR / 'placement_band.bin'}")


if __name__ == "__main__":
    main()
