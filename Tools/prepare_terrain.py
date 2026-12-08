"""Turn the USGS 1/3 arc-second DEM into an Unreal landscape heightmap.

Outputs (SourceData/generated/):
  teton_height.r16    8129x8129 little-endian uint16 heightmap (row 0 = north)
  teton_terrain.json  landscape transform, lake outlines, landmarks
  teton_preview.png   hillshade preview with lakes, for eyeballing

Run:  Tools/.venv/Scripts/python.exe Tools/prepare_terrain.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image
from scipy import ndimage
from skimage import measure

ROOT = Path(__file__).resolve().parents[1]
DEM = ROOT / "SourceData/raw/USGS_13_n44w111_20250122.tif"
OUT = ROOT / "SourceData/generated"

# Landscape layout: 64x64 components of one 127-quad section = 8128 quads.
QUADS_PER_SECTION = 127
COMPONENTS = 64
VERTS = QUADS_PER_SECTION * COMPONENTS + 1  # 8129
QUAD_M = 2.5  # metres per quad -> 20.32 km square
SIZE_M = (VERTS - 1) * QUAD_M

# Centre between Grand Teton and Jackson Lake.
CENTER_LAT = 43.800
CENTER_LON = -110.730

# World Z = (elevation - REF_ELEV_M) * 100 cm, keeping the valley near Z = 0.
REF_ELEV_M = 2000.0

MIN_LAKE_AREA_M2 = 30_000
MAX_LAKE_DEPTH_M = 35.0

LANDMARKS = {
    "GrandTeton": (43.7410, -110.8022),
    "MountMoran": (43.8353, -110.7760),
    "JennyLakeEastShore": (43.7535, -110.7195),
    "StringLake": (43.7845, -110.7290),
    "JacksonLakeSouth": (43.8590, -110.6560),
}


def metres_per_degree(lat_deg: float) -> tuple[float, float]:
    phi = math.radians(lat_deg)
    m_lat = 111132.954 - 559.822 * math.cos(2 * phi) + 1.175 * math.cos(4 * phi)
    m_lon = 111412.84 * math.cos(phi) - 93.5 * math.cos(3 * phi)
    return m_lat, m_lon


M_LAT, M_LON = metres_per_degree(CENTER_LAT)


def latlon_to_local(lat: float, lon: float) -> tuple[float, float]:
    """Metres east / south of the centre (Unreal +X east, +Y south)."""
    return (lon - CENTER_LON) * M_LON, (CENTER_LAT - lat) * M_LAT


def load_dem():
    with tifffile.TiffFile(DEM) as tif:
        page = tif.pages[0]
        scale = page.tags["ModelPixelScaleTag"].value
        tie = page.tags["ModelTiepointTag"].value
        data = page.asarray().astype(np.float32)
    # Tie point maps raster (i, j) to (lon, lat) of the pixel's top-left corner.
    lon0 = tie[3] - tie[0] * scale[0]
    lat0 = tie[4] + tie[1] * scale[1]
    return data, lon0, lat0, scale[0], scale[1]


def resample(data, lon0, lat0, dlon, dlat):
    half = SIZE_M / 2
    xs = np.linspace(-half, half, VERTS)  # east
    ys = np.linspace(-half, half, VERTS)  # south
    lons = CENTER_LON + xs / M_LON
    lats = CENTER_LAT - ys / M_LAT
    # Pixel centres sit half a pixel in from the top-left corner.
    cols = (lons - lon0) / dlon - 0.5
    rows = (lat0 - lats) / dlat - 0.5
    r0, r1 = int(rows.min()) - 4, int(rows.max()) + 5
    c0, c1 = int(cols.min()) - 4, int(cols.max()) + 5
    window = data[r0:r1, c0:c1]
    if (window < -1000).any():
        raise RuntimeError("DEM window contains no-data values")
    rr, cc = np.meshgrid(rows - r0, cols - c0, indexing="ij")
    out = np.empty((VERTS, VERTS), np.float32)
    # Bicubic, in bands to bound memory.
    band = 512
    for s in range(0, VERTS, band):
        out[s:s + band] = ndimage.map_coordinates(
            window, [rr[s:s + band], cc[s:s + band]], order=3, mode="nearest"
        )
    return out, window, (r0, c0), (rows, cols)


def find_lakes(window, offset, rows, cols):
    """Hydro-flattened lakes are exactly flat in the source DEM."""
    gy, gx = np.gradient(window.astype(np.float64))
    flat = (np.abs(gx) < 1e-4) & (np.abs(gy) < 1e-4)
    flat = ndimage.binary_opening(flat, iterations=1)
    labels, n = ndimage.label(flat)
    pixel_area = (M_LAT / 10800) * (M_LON / 10800)
    lakes = []
    r0, c0 = offset
    # Map the window-pixel mask onto the landscape grid.
    rr, cc = np.meshgrid(rows - r0, cols - c0, indexing="ij")
    for idx in range(1, n + 1):
        region = labels == idx
        area = region.sum() * pixel_area
        if area < MIN_LAKE_AREA_M2:
            continue
        elev = float(np.median(window[region]))
        grid_mask = ndimage.map_coordinates(region.astype(np.float32), [rr, cc], order=1) > 0.5
        if grid_mask.sum() == 0:
            continue
        lakes.append({"elevation_m": elev, "area_m2": float(area), "mask": grid_mask})
    lakes.sort(key=lambda l: -l["area_m2"])
    return lakes


def carve_lakes(height, lakes):
    """Give each flat lake surface a bowl-shaped bed below the waterline."""
    for lake in lakes:
        mask = lake["mask"]
        dist_m = ndimage.distance_transform_edt(mask) * QUAD_M
        depth = MAX_LAKE_DEPTH_M * (1 - np.exp(-dist_m / 120.0))
        depth = np.minimum(depth, np.sqrt(lake["area_m2"]) * 0.04 + 2.0)
        bed = lake["elevation_m"] - 0.6 - depth
        height[mask] = np.minimum(height[mask], bed[mask])


def lake_outline(mask):
    """Largest outer contour, simplified, in landscape grid coordinates."""
    padded = np.pad(mask.astype(np.float32), 1)
    contours = measure.find_contours(padded, 0.5)
    outer = max(contours, key=len) - 1  # undo padding
    simplified = measure.approximate_polygon(outer, tolerance=3.0)
    # find_contours closes the ring by repeating the first point; Unreal's closed
    # splines must not, or the lake surface triangulates to a fragment.
    if len(simplified) > 1 and np.allclose(simplified[0], simplified[-1]):
        simplified = simplified[:-1]
    return simplified  # (row, col)


def grid_to_world_cm(row, col):
    half = SIZE_M / 2
    x = (col * QUAD_M - half) * 100.0
    y = (row * QUAD_M - half) * 100.0
    return x, y


def hillshade(h):
    gy, gx = np.gradient(h, QUAD_M)
    slope = np.pi / 2 - np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    az, alt = np.radians(315), np.radians(40)
    shade = np.sin(alt) * np.sin(slope) + np.cos(alt) * np.cos(slope) * np.cos(az - aspect)
    return np.clip(shade, 0, 1)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    data, lon0, lat0, dlon, dlat = load_dem()
    print(f"DEM {data.shape}, origin ({lat0:.5f}, {lon0:.5f})")

    height, window, offset, (rows, cols) = resample(data, lon0, lat0, dlon, dlat)
    print(f"elevation {height.min():.1f} .. {height.max():.1f} m")

    lakes = find_lakes(window, offset, rows, cols)
    carve_lakes(height, lakes)

    zmin = math.floor(height.min()) - 5.0
    zmax = math.ceil(height.max()) + 5.0
    span_cm = (zmax - zmin) * 100.0
    scale_z = span_cm * 128.0 / 65535.0
    u16 = np.clip(np.round((height - zmin) / (zmax - zmin) * 65535.0), 0, 65535).astype("<u2")
    u16.tofile(OUT / "teton_height.r16")

    actor_z = (zmin - REF_ELEV_M) * 100.0 + 32768.0 * scale_z / 128.0
    half_cm = SIZE_M / 2 * 100.0

    lake_json = []
    for i, lake in enumerate(lakes):
        outline = lake_outline(lake["mask"])
        pts = [grid_to_world_cm(r, c) for r, c in outline]
        lake_json.append({
            "name": f"Lake{i}",
            "elevation_m": lake["elevation_m"],
            "surface_z_cm": (lake["elevation_m"] - REF_ELEV_M) * 100.0,
            "area_km2": lake["area_m2"] / 1e6,
            "outline_cm": [[round(x, 1), round(y, 1)] for x, y in pts],
        })
        print(f"lake {i}: {lake['elevation_m']:.1f} m, {lake['area_m2'] / 1e6:.3f} km2, {len(pts)} pts")

    landmarks = {}
    for name, (lat, lon) in LANDMARKS.items():
        x, y = latlon_to_local(lat, lon)
        col = (x + SIZE_M / 2) / QUAD_M
        row = (y + SIZE_M / 2) / QUAD_M
        elev = float(ndimage.map_coordinates(height, [[row], [col]], order=1)[0])
        landmarks[name] = {
            "x_cm": x * 100.0, "y_cm": y * 100.0,
            "ground_z_cm": (elev - REF_ELEV_M) * 100.0, "elevation_m": elev,
        }

    meta = {
        "source": DEM.name,
        "center_lat": CENTER_LAT, "center_lon": CENTER_LON,
        "verts": VERTS, "quads_per_section": QUADS_PER_SECTION, "sections_per_component": 1,
        "components": COMPONENTS, "quad_m": QUAD_M, "size_m": SIZE_M,
        "ref_elev_m": REF_ELEV_M, "zmin_m": zmin, "zmax_m": zmax,
        "location_cm": [-half_cm, -half_cm, actor_z],
        "scale": [QUAD_M * 100.0, QUAD_M * 100.0, scale_z],
        "heightmap": "teton_height.r16",
        "lakes": lake_json,
        "landmarks": landmarks,
    }
    (OUT / "teton_terrain.json").write_text(json.dumps(meta, indent=1))

    # Preview: hillshade tinted by elevation, lakes in blue, landmarks in red.
    small = height[::4, ::4]
    shade = hillshade(small)
    t = (small - small.min()) / (small.max() - small.min())
    rgb = np.stack([0.35 + 0.65 * t, 0.45 + 0.5 * t, 0.3 + 0.7 * t], -1) * shade[..., None]
    for lake in lakes:
        rgb[lake["mask"][::4, ::4]] = (0.15, 0.35, 0.7)
    img = (np.clip(rgb, 0, 1) * 255).astype(np.uint8)
    for lm in landmarks.values():
        c = int((lm["x_cm"] / 100 + SIZE_M / 2) / QUAD_M / 4)
        r = int((lm["y_cm"] / 100 + SIZE_M / 2) / QUAD_M / 4)
        img[max(r - 6, 0):r + 7, max(c - 6, 0):c + 7] = (230, 40, 40)
    Image.fromarray(img).resize((1600, 1600), Image.LANCZOS).save(OUT / "teton_preview.png")
    print(f"scale_z {scale_z:.3f}, actor_z {actor_z:.1f} cm, wrote {OUT}")


if __name__ == "__main__":
    main()
