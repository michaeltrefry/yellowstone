"""The in-game map (WILD-19): a shaded-relief picture of the Tetons square with its lakes, and
the data the game needs to use it.

Plain Python with numpy and Pillow (Tools/.venv or system python3), about 2 s:
    Tools/.venv/bin/python -I Tools/make_map_image.py
Reads only the project's own public-domain terrain data in SourceData/generated
(teton_terrain.json and the heightmap teton_height.r16, from USGS 3DEP) and writes there:
  teton_map.png   SIZE_PX x SIZE_PX RGB: elevation tint times a hillshade (sun from the north-west,
                  the cartographic convention), lakes filled from their outlines. Row 0 is north,
                  column 0 west; the picture covers the landscape exactly.
  teton_map.json  where the picture sits in the world, the labels (the landmarks of
                  teton_terrain.json) and a coarse height grid: the highest ground in each
                  GRID_QUADS x GRID_QUADS block of the landscape, which the game uses as a safe
                  height when a teleport's ground trace finds nothing (see HANDOFF, In-game map).
Tools/import_map.py (editor) then imports both into /Game/Terrain (T_TetonMap, DA_TetonMap).

Coordinates: Unreal +X is east (picture columns), +Y south (picture rows). A world point
(x, y) in cm is at picture position u = (x - min_x) / size, v = (y - min_y) / size, both 0..1,
which is pixel (u * SIZE_PX, v * SIZE_PX) measured from the picture's top-left corner.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "SourceData" / "generated"
OUT_PNG = "teton_map.png"
OUT_JSON = "teton_map.json"

SIZE_PX = 2048
# The coarse height grid: 64 quads (160 m) per block, 127 blocks across the 8128-quad landscape.
GRID_QUADS = 64
SUN_AZIMUTH_DEG = 315.0  # from the north-west, clockwise from north
SUN_ALTITUDE_DEG = 40.0
RELIEF_EXAGGERATION = 1.5
# Elevation tint (m, RGB): sage flats, forested slopes, rock, snow.
TINT = [
    (1950.0, (176, 186, 138)),
    (2150.0, (140, 165, 110)),
    (2500.0, (120, 140, 98)),
    (2900.0, (160, 150, 130)),
    (3300.0, (190, 186, 180)),
    (3700.0, (240, 240, 240)),
]
LAKE_FILL = (92, 142, 186)
LAKE_EDGE = (52, 96, 140)


# --- coordinates ---------------------------------------------------------------------------


class Frame:
    """Where the landscape (and so the picture) sits: its north-west corner and side, in cm."""

    def __init__(self, min_x_cm: float, min_y_cm: float, size_cm: float):
        self.min_x = float(min_x_cm)
        self.min_y = float(min_y_cm)
        self.size = float(size_cm)

    @classmethod
    def from_terrain(cls, terrain: dict) -> "Frame":
        quads = terrain["verts"] - 1
        side = quads * terrain["scale"][0]
        if abs(terrain["scale"][0] - terrain["scale"][1]) > 1e-6:
            raise ValueError("the landscape's X and Y scales differ")
        return cls(terrain["location_cm"][0], terrain["location_cm"][1], side)

    def world_to_uv(self, x_cm, y_cm):
        return (np.asarray(x_cm, np.float64) - self.min_x) / self.size, (np.asarray(y_cm, np.float64) - self.min_y) / self.size

    def uv_to_world(self, u, v):
        return self.min_x + np.asarray(u, np.float64) * self.size, self.min_y + np.asarray(v, np.float64) * self.size

    def world_to_px(self, x_cm, y_cm, size_px: int = SIZE_PX):
        u, v = self.world_to_uv(x_cm, y_cm)
        return u * size_px, v * size_px


def load_heights_cm(terrain: dict, gen: Path = GEN) -> np.ndarray:
    """The heightmap as world Z (cm), float32, [row = Y (north first), col = X (west first)]."""
    n = terrain["verts"]
    raw = np.fromfile(gen / terrain["heightmap"], dtype="<u2")
    if raw.size != n * n:
        raise ValueError(f"{terrain['heightmap']} has {raw.size} samples, expected {n} x {n}")
    raw = raw.reshape(n, n)
    # Landscape: Z = actor Z + (h - 32768) * scale_z / 128.
    z0 = terrain["location_cm"][2] - 32768.0 * terrain["scale"][2] / 128.0
    return (z0 + raw.astype(np.float32) * np.float32(terrain["scale"][2] / 128.0)).astype(np.float32)


def sample_bilinear(grid: np.ndarray, fx: np.ndarray, fy: np.ndarray) -> np.ndarray:
    """grid at fractional (column fx, row fy), clamped to the edges."""
    rows, cols = grid.shape
    fx = np.clip(fx, 0.0, cols - 1.0)
    fy = np.clip(fy, 0.0, rows - 1.0)
    x0 = np.minimum(np.floor(fx).astype(np.int64), cols - 2)
    y0 = np.minimum(np.floor(fy).astype(np.int64), rows - 2)
    tx = (fx - x0).astype(np.float32)
    ty = (fy - y0).astype(np.float32)
    a = grid[y0, x0] * (1 - tx) + grid[y0, x0 + 1] * tx
    b = grid[y0 + 1, x0] * (1 - tx) + grid[y0 + 1, x0 + 1] * tx
    return a * (1 - ty) + b * ty


def block_max(heights: np.ndarray, block: int) -> np.ndarray:
    """Highest sample of each block x block cell of quads, edges included (a vertex on a block
    edge counts for both blocks), so any point inside a block lies at or below its value."""
    quads = heights.shape[0] - 1
    if quads % block:
        raise ValueError(f"{quads} quads do not divide into blocks of {block}")
    n = quads // block
    out = np.empty((n, n), np.float32)
    for r in range(n):
        band = heights[r * block:(r + 1) * block + 1]
        for c in range(n):
            out[r, c] = band[:, c * block:(c + 1) * block + 1].max()
    return out


def label_text(key: str) -> str:
    """'JennyLakeEastShore' -> 'Jenny Lake East Shore'."""
    return " ".join(re.findall(r"[A-Z][a-z]*|[a-z]+|\d+", key))


# --- the picture ---------------------------------------------------------------------------


def hillshade(z_cm: np.ndarray, pixel_m: float) -> np.ndarray:
    """0..1 lighting of a height grid (rows south, columns east) by a sun at SUN_*."""
    z_m = z_cm.astype(np.float64) / 100.0 * RELIEF_EXAGGERATION
    dz_dy, dz_dx = np.gradient(z_m, pixel_m)  # +Y south, +X east
    # Surface normal in (east, north, up): north = -Y.
    nx, ny, nz = -dz_dx, dz_dy, np.ones_like(z_m)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz)
    az = np.radians(SUN_AZIMUTH_DEG)
    alt = np.radians(SUN_ALTITUDE_DEG)
    sun = (np.sin(az) * np.cos(alt), np.cos(az) * np.cos(alt), np.sin(alt))  # (east, north, up)
    return np.clip((nx * sun[0] + ny * sun[1] + nz * sun[2]) / norm, 0.0, 1.0)


def tint(elev_m: np.ndarray) -> np.ndarray:
    stops = np.array([s for s, _ in TINT])
    cols = np.array([c for _, c in TINT], np.float64)
    return np.stack([np.interp(elev_m, stops, cols[:, i]) for i in range(3)], axis=-1)


def lake_mask(lakes: list, frame: Frame, size_px: int, supersample: int = 4) -> np.ndarray:
    """0..1 coverage of each pixel by the lake outlines (antialiased by supersampling)."""
    big = size_px * supersample
    img = Image.new("L", (big, big), 0)
    draw = ImageDraw.Draw(img)
    for lake in lakes:
        outline = np.asarray(lake["outline_cm"], np.float64)
        px, py = frame.world_to_px(outline[:, 0], outline[:, 1], big)
        draw.polygon(list(zip(px.tolist(), py.tolist())), fill=255)
    return np.asarray(img.resize((size_px, size_px), Image.Resampling.BOX), np.float64) / 255.0


def render(terrain: dict, heights_cm: np.ndarray, size_px: int = SIZE_PX) -> np.ndarray:
    frame = Frame.from_terrain(terrain)
    quads = terrain["verts"] - 1
    centres = (np.arange(size_px) + 0.5) / size_px * quads  # pixel centres in vertex units
    fx, fy = np.meshgrid(centres, centres)
    z = sample_bilinear(heights_cm, fx, fy)
    shade = hillshade(z, frame.size / 100.0 / size_px)
    elev_m = z / 100.0 + terrain["ref_elev_m"]
    rgb = tint(elev_m) * (0.30 + 0.85 * shade[..., None])
    water = lake_mask(terrain["lakes"], frame, size_px)[..., None]
    # A darker rim: coverage that is partial, or full but next to dry land.
    edge = np.clip(water * (1 - water) * 4.0, 0.0, 1.0)
    rgb = rgb * (1 - water) + np.array(LAKE_FILL) * water
    rgb = rgb * (1 - edge) + np.array(LAKE_EDGE) * edge
    return np.clip(rgb, 0, 255).astype(np.uint8)


def map_data(terrain: dict, heights_cm: np.ndarray) -> dict:
    frame = Frame.from_terrain(terrain)
    grid = block_max(heights_cm, GRID_QUADS)
    return {
        "about": "In-game map (WILD-19); made by Tools/make_map_image.py from teton_terrain.json and "
                 "teton_height.r16. Picture row 0 is north (min Y), column 0 west (min X).",
        "image": OUT_PNG,
        "size_px": SIZE_PX,
        "world_min_cm": [frame.min_x, frame.min_y],
        "world_size_cm": frame.size,
        "labels": [
            {"key": key, "text": label_text(key), "x_cm": lm["x_cm"], "y_cm": lm["y_cm"]}
            for key, lm in terrain["landmarks"].items()
        ],
        "height_grid": {
            "cells": int(grid.shape[0]),
            "cell_cm": GRID_QUADS * terrain["scale"][0],
            "what": "highest ground (world Z, cm) in each cell, row-major, row 0 north",
            "max_z_cm": [round(float(z), 1) for z in grid.ravel()],
        },
    }


def main(gen: Path = GEN) -> int:
    terrain = json.loads((gen / "teton_terrain.json").read_text(encoding="utf-8"))
    heights = load_heights_cm(terrain, gen)
    Image.fromarray(render(terrain, heights), "RGB").save(gen / OUT_PNG, optimize=True)
    data = map_data(terrain, heights)
    # Lists of numbers on one line each (the height grid alone is 16,129 values).
    text = re.sub(r"\[\s+([-\d.,\s]+?)\s+\]", lambda m: "[" + " ".join(m.group(1).split()) + "]", json.dumps(data, indent=1))
    (gen / OUT_JSON).write_text(text + "\n", encoding="utf-8")
    print(f"wrote {gen / OUT_PNG} ({SIZE_PX} px) and {gen / OUT_JSON} "
          f"({len(data['labels'])} labels, {data['height_grid']['cells']}^2 height grid)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
