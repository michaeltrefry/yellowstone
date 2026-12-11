"""Turn the LANDFIRE 2025 Existing Vegetation Type map into a class map on the landscape grid.

Source (public domain, 30 m cells, USGS / LANDFIRE):
  - LF2025_EVT_CONUS raster, clipped from the LANDFIRE ImageServer in its own
    projection (EPSG:5070, NAD83 / Conus Albers) with the request box snapped to its
    30 m cell edges, so the download is the original cells, not resampled ones.
  - LF2025_EVT.csv, the attribute table (code -> EVT_NAME, EVT_LF, EVT_PHYS, EVT_GP_N, ...)
    from landfire.gov.
Both are fetched into SourceData/raw/ (git-ignored) on the first run and reused after.

Each EVT code is put in one of nine classes by matching its attribute names against
CLASS_RULES (first match wins), never by a list of numeric codes. Developed cells (roads,
buildings, urban vegetation) get no class: on the 30 m cells, each takes the most common
land class in the 5 x 5 cells around it, repeated until none is left.

Downloads are checked (TIFF signature; CSV header with VALUE and EVT_NAME) before they
are saved and again when reused, and the raster must be EPSG:5070 with exactly the
requested corner and size; otherwise the script stops and names the file to delete.

Grid: one class cell per 4 x 4 landscape quads = 10 m, 2032 x 2032 cells. 8128 quads
only divide by powers of two and 127, so 30 m (12 quads) does not fit; 10 m is the
nearest whole fraction that keeps every 30 m LANDFIRE cell's edge within 5 m of where
it really is (the LANDFIRE grid is rotated about 9 degrees against ours). 20 m would
move edges by up to 10 m and smear thin features (streamside willows); 5 m adds 4x the
size for no information. Each cell takes the LANDFIRE cell its centre falls in.

Outputs (SourceData/generated/):
  teton_vegetation.png         2032x2032 8-bit palette PNG; pixel value = class id,
                               row 0 = north, col 0 = west (like the heightmap)
  teton_vegetation.json        class legend, grid mapping, source, EVT -> class table
                               with cell counts, lake overlap check
  teton_vegetation_preview.png classes over a hillshade, lake outlines in white
  teton_vegetation_jenny_string.png  10 m detail around Jenny and String Lakes

Needs only numpy and Pillow. Run:  Tools/.venv/bin/python -I Tools/prepare_vegetation.py
(Windows: Tools/.venv/Scripts/python.exe -I Tools/prepare_vegetation.py)
Run prepare_terrain.py first if the terrain changed (this reads teton_terrain.json and
teton_height.r16).
"""

from __future__ import annotations

import csv
import json
import math
import re
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "SourceData/generated"
RAW_RASTER_DIR = ROOT / "SourceData/raw/landfire_evt"
RAW_TABLE_DIR = ROOT / "SourceData/raw/landfire_evt_table"

SERVICE = "https://lfps.usgs.gov/arcgis/rest/services/Landfire_LF2025/LF2025_EVT_CONUS/ImageServer"
TABLE_URL = "https://landfire.gov/sites/default/files/CSV/LF2025/LF2025_EVT.csv"
USER_AGENT = "Mozilla/5.0 (compatible; terrain-data-script)"

CELL_QUADS = 4  # class cell = 4 x 4 landscape quads (10 m)
PAD_M = 300.0  # extra LANDFIRE coverage around the landscape

# EPSG:5070 NAD83 / Conus Albers (GRS80 ellipsoid).
ALBERS = dict(a=6378137.0, f=1 / 298.257222101, lat1=29.5, lat2=45.5, lat0=23.0, lon0=-96.0)
SRC_CELL_M = 30.0
SRC_GRID_ORIGIN = 15.0  # LANDFIRE CONUS cell edges sit at 30 k + 15 m in EPSG:5070

# id, name, colour (preview and palette). id 0 = no data.
CLASSES = [
    (0, "nodata", (0, 0, 0)),
    (1, "lodgepole_pine", (46, 110, 52)),
    (2, "spruce_fir", (18, 70, 60)),
    (3, "aspen", (150, 200, 60)),
    (4, "sagebrush", (180, 170, 120)),
    (5, "meadow", (225, 215, 90)),
    (6, "willow_wetland", (110, 190, 170)),
    (7, "bare_rock", (140, 130, 125)),
    (8, "snow", (245, 250, 255)),
    (9, "water", (40, 90, 200)),
]
CLASS_ID = {name: cid for cid, name, _ in CLASSES}
# Not a class: these LANDFIRE cells take the most common land class around them.
FILL = "fill_from_neighbours"
FILL_ID = 255
FILL_WINDOW = 5  # neighbourhood, in 30 m LANDFIRE cells
FILL_NEVER = ("nodata", "water")  # classes a filled cell never takes

# (class, attribute, regex, proxy). Matched case-insensitively; first match wins, so
# special cases go before general ones. `proxy` is None when the EVT is what the class
# says; otherwise it explains the stand-in, and large EVTs matched by a proxy rule are
# reported as guesses.
CLASS_RULES = [
    ("nodata", "EVT_NAME", r"Fill-NoData", None),
    # The game has no roads or buildings: developed and urban cells (all of their
    # EVT_PHYS values start "Developed") get the land around them instead.
    (FILL, "EVT_PHYS", r"^Developed", None),
    # Likewise quarries and gravel pits (none on the playable map; some around it, WILD-24).
    (FILL, "EVT_PHYS", r"^Quarries", None),
    ("water", "EVT_PHYS", r"Open Water", None),
    ("snow", "EVT_PHYS", r"Snow-Ice", None),
    ("bare_rock", "EVT_PHYS", r"Sparsely Vegetated|Barren", None),
    ("bare_rock", "EVT_NAME", r"Bedrock|Scree|Cliff|Talus|Barren", None),
    ("aspen", "EVT_NAME", r"Aspen", None),
    ("lodgepole_pine", "EVT_NAME", r"Lodgepole", None),
    ("willow_wetland", "EVT_NAME", r"Riparian Woodland",
     "riparian woodland (cottonwood, blue spruce) has no class of its own"),
    ("willow_wetland", "EVT_PHYS", r"Riparian", None),
    ("willow_wetland", "EVT_NAME", r"Wetland|Fen|Marsh|Willow|Floodplain|Swamp", None),
    ("spruce_fir", "EVT_NAME", r"Spruce-Fir|Engelmann|Subalpine Fir", None),
    ("spruce_fir", "EVT_LF", r"^Tree$",
     "other conifer (Douglas-fir, whitebark / limber pine) drawn as spruce-fir"),
    ("meadow", "EVT_LF", r"^Herb$", None),
    ("meadow", "EVT_NAME", r"\b(Alpine|Subalpine)\b",
     "alpine / subalpine low shrubs read as tundra or meadow, not sagebrush"),
    ("sagebrush", "EVT_NAME", r"Sagebrush|Bitterbrush", None),
    ("sagebrush", "EVT_LF", r"^Shrub$", "other low-elevation shrubland drawn as sagebrush"),
    ("meadow", "EVT_PHYS", r"Agricultur", "cropland drawn as meadow"),
]
GUESS_REPORT_PERCENT = 0.5

# Lakes in teton_terrain.json are unnamed; name them by points inside their outlines.
# Phelps Lake (43.64 N) lies south of the map, so it cannot be checked.
LAKE_NAMES = {
    "Jackson": [(43.860, -110.680)],
    "Jenny": [(43.7633, -110.7331)],
    "Leigh": [(43.8106, -110.7316)],
    "String": [(43.7853, -110.7329), (43.7918, -110.7289)],  # two outlines
    "Bradley": [(43.7140, -110.7555)],
    "Solitude": [(43.7922, -110.8444)],
}
MIN_IOU_LAKE_KM2 = 0.1


def metres_per_degree(lat_deg: float) -> tuple[float, float]:
    """Same local projection as prepare_terrain.py."""
    phi = math.radians(lat_deg)
    m_lat = 111132.954 - 559.822 * math.cos(2 * phi) + 1.175 * math.cos(4 * phi)
    m_lon = 111412.84 * math.cos(phi) - 93.5 * math.cos(3 * phi)
    return m_lat, m_lon


def albers_forward(lat_deg, lon_deg):
    """Ellipsoidal Albers equal-area (Snyder, Map Projections, eq. 14-1..14-15)."""
    a, f = ALBERS["a"], ALBERS["f"]
    e2 = f * (2 - f)
    e = math.sqrt(e2)

    def q(phi):
        s = np.sin(phi)
        return (1 - e2) * (s / (1 - e2 * s * s) - np.log((1 - e * s) / (1 + e * s)) / (2 * e))

    def m(phi):
        s = np.sin(phi)
        return np.cos(phi) / np.sqrt(1 - e2 * s * s)

    p1, p2, p0 = (math.radians(ALBERS[k]) for k in ("lat1", "lat2", "lat0"))
    m1, m2 = m(p1), m(p2)
    q1, q2, q0 = q(p1), q(p2), q(p0)
    n = (m1 * m1 - m2 * m2) / (q2 - q1)
    c = m1 * m1 + n * q1
    rho0 = a * math.sqrt(c - n * q0) / n
    phi = np.radians(np.asarray(lat_deg, np.float64))
    rho = a * np.sqrt(c - n * q(phi)) / n
    theta = n * np.radians(np.asarray(lon_deg, np.float64) - ALBERS["lon0"])
    return rho * np.sin(theta), rho0 - rho * np.cos(theta)


class Grid:
    """The class grid: cell (row, col) covers landscape quads 4*row.. and 4*col.."""

    def __init__(self, meta):
        self.center_lat = meta["center_lat"]
        self.center_lon = meta["center_lon"]
        self.size_m = meta["size_m"]
        self.quad_m = meta["quad_m"]
        quads = meta["verts"] - 1
        assert quads % CELL_QUADS == 0, quads
        self.n = quads // CELL_QUADS
        self.cell_m = self.quad_m * CELL_QUADS
        self.m_lat, self.m_lon = metres_per_degree(self.center_lat)

    def local_to_latlon(self, x_m, y_m):
        """Metres east / south of the centre -> lat, lon (inverse of prepare_terrain)."""
        return self.center_lat - y_m / self.m_lat, self.center_lon + x_m / self.m_lon

    def cell_centres_m(self):
        c = -self.size_m / 2 + (np.arange(self.n) + 0.5) * self.cell_m
        return c  # same for x (east, by column) and y (south, by row)

    def world_cm_to_cell(self, x_cm, y_cm):
        """World cm -> continuous cell coordinates (col, row); cell centres at k + 0.5."""
        half = self.size_m / 2
        return (x_cm / 100 + half) / self.cell_m, (y_cm / 100 + half) / self.cell_m


def request_box(grid):
    """EPSG:5070 box covering the landscape plus PAD_M, snapped out to LANDFIRE cell edges."""
    half = grid.size_m / 2
    t = np.linspace(-half, half, 201)
    edge_x = np.concatenate([t, t, np.full_like(t, -half), np.full_like(t, half)])
    edge_y = np.concatenate([np.full_like(t, -half), np.full_like(t, half), t, t])
    lat, lon = grid.local_to_latlon(edge_x, edge_y)
    x, y = albers_forward(lat, lon)

    def snap(v, up):
        k = (v - SRC_GRID_ORIGIN) / SRC_CELL_M
        return SRC_GRID_ORIGIN + SRC_CELL_M * (math.ceil(k) if up else math.floor(k))

    xmin, xmax = snap(x.min() - PAD_M, False), snap(x.max() + PAD_M, True)
    ymin, ymax = snap(y.min() - PAD_M, False), snap(y.max() + PAD_M, True)
    return xmin, ymin, xmax, ymax


def is_tiff(head: bytes) -> bool:
    return head[:4] in (b"II*\0", b"MM\0*")


def is_evt_table(head: bytes) -> bool:
    first = head.decode("utf-8-sig", errors="replace").splitlines()[:1]
    columns = first[0].split(",") if first else []
    return "VALUE" in columns and "EVT_NAME" in columns


def get_file(url, dest, valid, what):
    """Download `url` to `dest` unless a valid copy is there. A download is checked with
    `valid(first bytes)` before it is moved into place, and so is a reused file."""
    if dest.exists():
        with dest.open("rb") as fh:
            head = fh.read(4096)
        if not valid(head):
            raise RuntimeError(f"{dest} is not a valid {what} (it starts {head[:80]!r}); "
                               f"delete it and rerun to download it again from {url}")
        print(f"reusing {dest.relative_to(ROOT)}")
        return
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = resp.read()
    if not valid(data[:4096]):
        raise RuntimeError(f"{url} did not return a {what}; it starts {data[:200]!r}")
    part = dest.with_name(dest.name + ".part")
    part.write_bytes(data)
    part.replace(dest)
    print(f"fetched {dest.name}: {len(data) / 1e6:.2f} MB from {url}")


def get_raster(box):
    xmin, ymin, xmax, ymax = box
    width = int(round((xmax - xmin) / SRC_CELL_M))
    height = int(round((ymax - ymin) / SRC_CELL_M))
    params = {
        "bbox": f"{xmin:.0f},{ymin:.0f},{xmax:.0f},{ymax:.0f}",
        "bboxSR": 5070, "imageSR": 5070,
        "size": f"{width},{height}",
        "format": "tiff", "pixelType": "S16", "noData": -9999,
        "interpolation": "RSP_NearestNeighbor", "f": "image",
    }
    url = f"{SERVICE}/exportImage?{urllib.parse.urlencode(params)}"
    RAW_RASTER_DIR.mkdir(parents=True, exist_ok=True)
    dest = RAW_RASTER_DIR / f"LF2025_EVT_{xmin:.0f}_{ymin:.0f}_{xmax:.0f}_{ymax:.0f}.tif"
    get_file(url, dest, is_tiff, "TIFF")
    return dest, url, (height, width)


def get_table():
    RAW_TABLE_DIR.mkdir(parents=True, exist_ok=True)
    dest = RAW_TABLE_DIR / "LF2025_EVT.csv"
    get_file(TABLE_URL, dest, is_evt_table, "EVT attribute table (CSV with VALUE, EVT_NAME)")
    with dest.open(newline="", encoding="utf-8-sig") as fh:
        return {int(row["VALUE"]): row for row in csv.DictReader(fh)}


def load_raster(path, box, shape, cell_m=SRC_CELL_M):
    """Read the GeoTIFF; fail unless it is exactly the EPSG:5070 cells we asked for (cell_m
    square cells; prepare_landcover.py reads a 90 m clip with it)."""
    img = Image.open(path)
    tags = img.tag_v2
    scale = tags.get(33550)  # ModelPixelScaleTag
    tie = tags.get(33922)  # ModelTiepointTag
    keys = tags.get(34735)  # GeoKeyDirectoryTag
    data = np.array(img)
    if data.dtype != np.int16:
        data = data.astype(np.int16)
    bad = f"{path} does not match its request; delete it and rerun"
    if scale is None or tie is None or not keys:
        raise RuntimeError(f"{bad} (no GeoTIFF tags)")
    geokeys = {keys[i]: keys[i + 3] for i in range(4, len(keys), 4)}
    crs = geokeys.get(3072)  # ProjectedCSTypeGeoKey
    raster_type = geokeys.get(1025, 1)  # GTRasterTypeGeoKey: 1 PixelIsArea, 2 PixelIsPoint
    x0 = tie[3] - tie[0] * scale[0]
    y0 = tie[4] + tie[1] * scale[1]
    if raster_type == 2:  # tie point is a cell centre
        x0 -= scale[0] / 2
        y0 += scale[1] / 2
    print(f"EVT raster {data.shape[1]}x{data.shape[0]}, EPSG:{crs}, cell {scale[0]} x {scale[1]} m, "
          f"top-left ({x0:.1f}, {y0:.1f}), raster type {raster_type}")
    xmin, _, _, ymax = box
    if crs != 5070:
        raise RuntimeError(f"{bad} (ProjectedCSTypeGeoKey is {crs}, expected 5070)")
    if abs(scale[0] - cell_m) > 1e-6 or abs(scale[1] - cell_m) > 1e-6:
        raise RuntimeError(f"{bad} (cells are {scale[0]} x {scale[1]} m, expected {cell_m})")
    if abs(x0 - xmin) > 0.01 or abs(y0 - ymax) > 0.01:
        raise RuntimeError(f"{bad} (top-left corner ({x0}, {y0}), requested ({xmin}, {ymax}))")
    if data.shape != shape:
        raise RuntimeError(f"{bad} ({data.shape[1]}x{data.shape[0]} cells, requested "
                           f"{shape[1]}x{shape[0]})")
    return data, x0, y0, float(scale[0]), float(scale[1])


def classify_codes(table, codes):
    lut = {}
    rules = [(cls, attr, re.compile(rx, re.I), proxy) for cls, attr, rx, proxy in CLASS_RULES]
    for code in codes:
        row = table.get(int(code))
        if row is None:
            raise RuntimeError(f"EVT code {code} is not in the attribute table")
        for cls, attr, rx, proxy in rules:
            if rx.search(row.get(attr, "")):
                lut[int(code)] = (cls, f"{attr} ~ /{rx.pattern}/", proxy)
                break
        else:
            raise RuntimeError(f"no rule for EVT {code} {row['EVT_NAME']} "
                               f"(LF {row['EVT_LF']}, PHYS {row['EVT_PHYS']})")
    return lut


def fill_from_neighbours(cls, window=FILL_WINDOW):
    """Give every FILL_ID cell the most common land class in the window x window cell square
    around it (ties: the lower class id), repeating until none is left. Returns the cell
    count."""
    cls = cls.copy()
    candidates = [cid for cid, name, _ in CLASSES if name not in FILL_NEVER]
    r = window // 2
    todo = cls == FILL_ID
    total = int(todo.sum())
    while todo.any():
        best = np.zeros(cls.shape, np.int32)
        best_id = np.zeros(cls.shape, np.uint8)
        for cid in candidates:
            ii = np.pad(cls == cid, r).astype(np.int32).cumsum(0).cumsum(1)
            ii = np.pad(ii, ((1, 0), (1, 0)))
            w = window
            count = ii[w:, w:] - ii[:-w, w:] - ii[w:, :-w] + ii[:-w, :-w]
            better = count > best
            best[better] = count[better]
            best_id[better] = cid
        done = todo & (best > 0)
        if not done.any():
            raise RuntimeError(f"{int(todo.sum())} developed cells have no land around them")
        cls[done] = best_id[done]
        todo &= ~done
    return cls, total


def sample_onto_grid(grid, evt, x0, y0, sx, sy):
    c = grid.cell_centres_m()
    xs, ys = np.meshgrid(c, c)  # xs varies along columns (east), ys along rows (south)
    lat, lon = grid.local_to_latlon(xs, ys)
    px, py = albers_forward(lat, lon)
    cols = np.floor((px - x0) / sx).astype(np.int64)
    rows = np.floor((y0 - py) / sy).astype(np.int64)
    if cols.min() < 0 or rows.min() < 0 or cols.max() >= evt.shape[1] or rows.max() >= evt.shape[0]:
        raise RuntimeError("landscape reaches outside the EVT download")
    return evt[rows, cols]


def lake_masks(grid, meta):
    """Rasterise each lake outline onto the class grid (cell centre inside polygon)."""
    out = []
    for lake in meta["lakes"]:
        img = Image.new("1", (grid.n, grid.n), 0)
        pts = []
        for x_cm, y_cm in lake["outline_cm"]:
            col, row = grid.world_cm_to_cell(x_cm, y_cm)
            pts.append((col - 0.5, row - 0.5))  # PIL puts pixel centres on integers
        ImageDraw.Draw(img).polygon(pts, fill=1)
        out.append(np.array(img, bool))
    return out


def lake_names(grid, masks):
    """Name -> indices of the lake outlines containing that name's points."""
    out = {}
    for name, points in LAKE_NAMES.items():
        for lat, lon in points:
            x = (lon - grid.center_lon) * grid.m_lon
            y = (grid.center_lat - lat) * grid.m_lat
            col = int((x + grid.size_m / 2) / grid.cell_m)
            row = int((y + grid.size_m / 2) / grid.cell_m)
            for i, mask in enumerate(masks):
                if 0 <= row < grid.n and 0 <= col < grid.n and mask[row, col]:
                    out.setdefault(name, []).append(i)
    return out


def dilate(mask, cells):
    """Grow a boolean mask by `cells` in every direction (square, done per axis)."""
    out = mask.copy()
    for view in (out, out.T):
        src = view.copy()
        for s in range(1, cells + 1):
            view[s:] |= src[:-s]
            view[:-s] |= src[s:]
    return out


def lake_overlap(grid, meta, classes):
    """IoU of LANDFIRE water against the lake outlines, and the best whole-cell shift."""
    water = classes == CLASS_ID["water"]
    masks = lake_masks(grid, meta)
    all_lakes = np.zeros_like(water)
    for m in masks:
        all_lakes |= m
    near = 20  # compare within 200 m of the outline, so other water nearby doesn't count

    def overlap(label, mask, area_km2):
        zone = dilate(mask, near) & ~(all_lakes & ~mask)
        w = water & zone
        inter = int((w & mask).sum())
        union = int((w | mask).sum())
        return {
            "lake": label, "area_km2": round(area_km2, 3),
            "iou": round(inter / union, 3) if union else 0.0,
            "outline_covered_by_water": round(inter / max(int(mask.sum()), 1), 3),
            "water_inside_outline": round(inter / max(int(w.sum()), 1), 3),
        }

    named = lake_names(grid, masks)
    index_name = {i: name for name, idx in named.items() for i in idx}
    results = []
    for i, (lake, mask) in enumerate(zip(meta["lakes"], masks)):
        if lake["area_km2"] >= MIN_IOU_LAKE_KM2 or i in index_name:
            label = f"{lake['name']} ({index_name.get(i, 'unnamed')})"
            results.append(overlap(label, mask, lake["area_km2"]))
    for name, idx in named.items():
        if len(idx) > 1:
            mask = np.zeros_like(water)
            for i in idx:
                mask |= masks[i]
            area = sum(meta["lakes"][i]["area_km2"] for i in idx)
            results.append(overlap(f"{name} (all {len(idx)} outlines)", mask, area))

    # Georeferencing check: the IoU of all lakes over whole-cell shifts of the water.
    region = dilate(all_lakes, near)
    best = None
    for dr in range(-3, 4):
        for dc in range(-3, 4):
            shifted = np.roll(np.roll(water, dr, 0), dc, 1) & region
            iou = (shifted & all_lakes).sum() / max((shifted | all_lakes).sum(), 1)
            if best is None or iou > best[0]:
                best = (float(iou), dr, dc)
    base = (water & region & all_lakes).sum() / max(((water & region) | all_lakes).sum(), 1)
    cell_km2 = grid.cell_m ** 2 / 1e6
    outside = water & ~dilate(all_lakes, 3)  # more than 30 m from any outline
    near_lake = outside & dilate(all_lakes, 50)  # ... but within 500 m of one
    check = {
        "iou_all_lakes": round(float(base), 4), "best_shift_iou": round(best[0], 4),
        "best_shift_m_south": best[1] * grid.cell_m, "best_shift_m_east": best[2] * grid.cell_m,
        "water_km2": round(float(water.sum()) * cell_km2, 2),
        "outlines_km2": round(float(all_lakes.sum()) * cell_km2, 2),
        "water_beyond_30m_of_outlines_km2": round(float(outside.sum()) * cell_km2, 2),
        "of_which_within_500m_of_a_lake_km2": round(float(near_lake.sum()) * cell_km2, 2),
    }
    return results, check, masks


def hillshade(h, spacing):
    gy, gx = np.gradient(h, spacing)
    slope = np.pi / 2 - np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    az, alt = np.radians(315), np.radians(40)
    shade = np.sin(alt) * np.sin(slope) + np.cos(alt) * np.cos(slope) * np.cos(az - aspect)
    return np.clip(shade, 0, 1)


def load_cell_heights(grid, meta):
    """Terrain height (m) at each class cell centre (vertex 4k + 2)."""
    n = meta["verts"]
    full = np.memmap(GEN / meta["heightmap"], dtype="<u2", mode="r", shape=(n, n))
    k = CELL_QUADS // 2
    sub = np.asarray(full[k::CELL_QUADS, k::CELL_QUADS][:grid.n, :grid.n], np.float32)
    return meta["zmin_m"] + sub / 65535.0 * (meta["zmax_m"] - meta["zmin_m"])


def blend(classes, shade, masks):
    pal = np.array([c for _, _, c in CLASSES], np.float32) / 255.0
    rgb = pal[classes] * (0.35 + 0.65 * shade[..., None])
    img = (np.clip(rgb, 0, 1) * 255).astype(np.uint8)
    outline = np.zeros(classes.shape, bool)
    for m in masks:
        outline |= m & ~np.array(Image.fromarray(m.astype(np.uint8) * 255)
                                 .filter(ImageFilter.MinFilter(3)), bool)
    img[outline] = (255, 255, 255)
    return img


def legend(img, scale=1):
    draw = ImageDraw.Draw(img)
    y = 6
    for cid, name, colour in CLASSES[1:]:
        draw.rectangle([6, y, 6 + 14 * scale, y + 14 * scale], fill=colour, outline=(0, 0, 0))
        draw.text((12 + 14 * scale, y + 2), name, fill=(255, 255, 255), stroke_width=2,
                  stroke_fill=(0, 0, 0))
        y += 18 * scale
    return img


def main():
    meta = json.loads((GEN / "teton_terrain.json").read_text())
    grid = Grid(meta)
    box = request_box(grid)
    print(f"class grid {grid.n}x{grid.n} at {grid.cell_m} m; EPSG:5070 box {box}")

    raster_path, raster_url, shape = get_raster(box)
    table = get_table()
    evt, x0, y0, sx, sy = load_raster(raster_path, box, shape)

    # Classify the 30 m LANDFIRE cells, fill the developed ones from their neighbours,
    # then take each 10 m cell's class from the LANDFIRE cell its centre falls in.
    raster_codes = np.unique(evt)
    lut = classify_codes(table, raster_codes)
    lo = int(raster_codes.min())
    code_to_class = np.zeros(int(raster_codes.max()) - lo + 1, np.uint8)
    for code in raster_codes:
        cls = lut[int(code)][0]
        code_to_class[int(code) - lo] = FILL_ID if cls == FILL else CLASS_ID[cls]
    evt_classes, filled_src = fill_from_neighbours(code_to_class[evt.astype(np.int64) - lo])
    classes = sample_onto_grid(grid, evt_classes, x0, y0, sx, sy)
    grid_evt = sample_onto_grid(grid, evt, x0, y0, sx, sy)
    codes, counts = np.unique(grid_evt, return_counts=True)
    filled = code_to_class[grid_evt.astype(np.int64) - lo] == FILL_ID
    cell_km2 = grid.cell_m ** 2 / 1e6
    fill_report = {
        "landfire_cells_filled": filled_src,
        "map_km2": round(float(filled.sum()) * cell_km2, 3),
        "map_percent": round(100.0 * float(filled.mean()), 3),
        "became": {name: round(float((filled & (classes == cid)).sum()) * cell_km2, 3)
                   for cid, name, _ in CLASSES if (filled & (classes == cid)).any()},
    }

    total = classes.size
    mapping = []
    guesses = []
    print("\nEVT -> class (% of map, * = proxy rule), largest first:")
    for code, cnt in sorted(zip(codes, counts), key=lambda t: -t[1]):
        row = table[int(code)]
        cls, why, proxy = lut[int(code)]
        pct = 100.0 * cnt / total
        mapping.append({
            "evt": int(code), "evt_name": row["EVT_NAME"], "evt_lf": row["EVT_LF"],
            "evt_phys": row["EVT_PHYS"], "evt_gp_n": row["EVT_GP_N"],
            "class": cls, "rule": why, "proxy": proxy, "cells": int(cnt), "percent": round(pct, 3),
        })
        if proxy and pct >= GUESS_REPORT_PERCENT:
            guesses.append((pct, row["EVT_NAME"], cls, proxy))
        print(f"  {pct:6.2f}%  {int(code):5d}  {row['EVT_NAME'][:62]:62s} [{row['EVT_LF']}/"
              f"{row['EVT_PHYS']}] -> {cls}{' *' if proxy else ''}")
    print(f"\nguessed (proxy rule, {GUESS_REPORT_PERCENT}% of the map or more):")
    for pct, name, cls, proxy in guesses:
        print(f"  {pct:5.2f}%  {name} -> {cls}: {proxy}")
    print(f"\ndeveloped cells filled from their neighbours: {filled_src} LANDFIRE cells; "
          f"{fill_report['map_km2']} km2 ({fill_report['map_percent']}%) of the map, which became "
          + ", ".join(f"{k} {v} km2" for k, v in fill_report["became"].items()))

    print("\nclass areas:")
    legend_json = []
    for cid, name, colour in CLASSES:
        cnt = int((classes == cid).sum())
        pct = 100.0 * cnt / total
        legend_json.append({"id": cid, "name": name, "colour": list(colour),
                            "cells": cnt, "percent": round(pct, 3)})
        if cid:
            print(f"  {cid} {name:15s} {pct:6.2f}%  {cnt * grid.cell_m ** 2 / 1e6:7.2f} km2")
    if (classes == 0).any():
        raise RuntimeError(f"{int((classes == 0).sum())} cells have no data")

    ious, check, masks = lake_overlap(grid, meta, classes)
    print("\nLANDFIRE water vs teton_terrain.json lake outlines (within 200 m of each):")
    for r in ious:
        print(f"  {r['lake']:26s} {r['area_km2']:7.3f} km2  IoU {r['iou']:.3f}  (outline covered "
              f"by water {r['outline_covered_by_water']:.3f}, water inside outline "
              f"{r['water_inside_outline']:.3f})")
    print(f"  all lakes IoU {check['iou_all_lakes']:.4f}; best whole-cell shift of the water "
          f"{check['best_shift_m_east']:+.0f} m east, {check['best_shift_m_south']:+.0f} m south "
          f"(IoU {check['best_shift_iou']:.4f})")
    print(f"  water {check['water_km2']} km2, lake outlines {check['outlines_km2']} km2; water more "
          f"than 30 m from any outline {check['water_beyond_30m_of_outlines_km2']} km2, of which "
          f"{check['of_which_within_500m_of_a_lake_km2']} km2 within 500 m of a lake")

    # Class map: palette PNG, pixel = class id.
    img = Image.fromarray(classes, "P")
    pal = [v for _, _, c in CLASSES for v in c]
    img.putpalette(pal + [0] * (768 - len(pal)))
    img.save(GEN / "teton_vegetation.png", optimize=True)

    half_cm = grid.size_m / 2 * 100
    out = {
        "source": {
            "dataset": "LANDFIRE 2025 Existing Vegetation Type (LF2025_EVT_CONUS), public domain",
            "raster_request": raster_url, "raster_file": raster_path.name,
            "attribute_table": TABLE_URL,
            "crs": "EPSG:5070 NAD83 / Conus Albers", "box_5070": list(box),
            "cell_m": SRC_CELL_M,
        },
        "class_map": "teton_vegetation.png",
        "grid": {
            "cells": grid.n, "cell_m": grid.cell_m, "cell_quads": CELL_QUADS,
            "row0": "north", "col0": "west",
            "origin_cm": [-half_cm, -half_cm],
            "note": "cell (row, col) covers world X [origin + col*cell, +cell) and Y [origin + "
                    "row*cell, +cell) in cm (Unreal +X east, +Y south); i.e. landscape quads "
                    "4*col..4*col+3 and 4*row..4*row+3. Value = class id at the cell centre "
                    "(nearest LANDFIRE cell).",
        },
        "classes": legend_json,
        "rules": [{"class": c, "attribute": a, "regex": rx, "proxy": p}
                  for c, a, rx, p in CLASS_RULES],
        "evt_mapping": mapping,
        "developed_fill": {"window_cells": FILL_WINDOW, "never": list(FILL_NEVER), **fill_report},
        "lake_check": {"lakes": ious, **check},
    }
    (GEN / "teton_vegetation.json").write_text(json.dumps(out, indent=1))

    # Previews.
    h = load_cell_heights(grid, meta)
    shade = hillshade(h, grid.cell_m)
    rgb = blend(classes, shade, masks)
    small = Image.fromarray(rgb).resize((1016, 1016), Image.LANCZOS)
    legend(small).save(GEN / "teton_vegetation_preview.png", optimize=True)

    # Jenny + String Lakes: x -3.5 .. 3.5 km east, y -0.2 .. 7.8 km south of the centre.
    c0, r0 = grid.world_cm_to_cell(-350000, -20000)
    c1, r1 = grid.world_cm_to_cell(350000, 780000)
    crop = Image.fromarray(rgb[int(r0):int(r1), int(c0):int(c1)])
    crop = crop.resize((crop.width * 2, crop.height * 2), Image.NEAREST)
    legend(crop).save(GEN / "teton_vegetation_jenny_string.png", optimize=True)
    for name in ("teton_vegetation.png", "teton_vegetation.json",
                 "teton_vegetation_preview.png", "teton_vegetation_jenny_string.png"):
        print(f"wrote {name}: {(GEN / name).stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
