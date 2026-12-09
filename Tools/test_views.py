"""The five fixed test views of the Tetons map, as -ViewFrom=X,Y,Z,Pitch,Yaw arguments.

Each view puts the character's capsule centre EYE_CM above the ground (the camera
sits 70 cm higher, so the eye is about 2.4 m up) and looks at a target, so the views follow
the terrain if the heightmap changes. Used by view_check.sh; run directly to print
them. Needs numpy (system python3 or Tools/.venv).

  jenny_lake_shore   east shore of Jenny Lake, looking across the water at the range
  sagebrush_flats    the Potholes outwash plain, looking west towards the Grand Teton
  forest_edge        open flats east of Jenny Lake, looking at the forest on its shore
  alpine_lake        east shore of the 2927 m lake, looking across it
  grand_teton_slope  1.2 km east of the summit, looking up at it
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

GEN = Path(__file__).resolve().parents[1] / "SourceData/generated"
EYE_CM = 170.0


def _load():
    meta = json.loads((GEN / "teton_terrain.json").read_text(encoding="utf-8"))
    n = meta["verts"]
    raw = np.fromfile(GEN / meta["heightmap"], dtype="<u2").reshape(n, n)
    return meta, raw


def ground_z_cm(meta, raw, x_cm, y_cm):
    """World Z of the terrain at (x, y), interpolated like the landscape."""
    half, q = meta["size_m"] / 2, meta["quad_m"]
    c, r = (x_cm / 100 + half) / q, (y_cm / 100 + half) / q
    r0, c0 = int(math.floor(r)), int(math.floor(c))
    fr, fc = r - r0, c - c0
    h = raw[r0:r0 + 2, c0:c0 + 2].astype(np.float64)
    v = (h[0, 0] * (1 - fc) + h[0, 1] * fc) * (1 - fr) + (h[1, 0] * (1 - fc) + h[1, 1] * fc) * fr
    elev = meta["zmin_m"] + v / 65535.0 * (meta["zmax_m"] - meta["zmin_m"])
    return (elev - meta["ref_elev_m"]) * 100.0


def views():
    meta, raw = _load()
    lm = meta["landmarks"]
    summit = (lm["GrandTeton"]["x_cm"], lm["GrandTeton"]["y_cm"])
    jenny_east = (lm["JennyLakeEastShore"]["x_cm"], lm["JennyLakeEastShore"]["y_cm"])

    alpine = min(meta["lakes"], key=lambda lake: abs(lake["elevation_m"] - 2927))
    pts = np.asarray(alpine["outline_cm"])
    east = pts[np.argmax(pts[:, 0])]
    centre = tuple(pts.mean(axis=0))

    # name, camera xy, target xy, target height above its ground (cm), fixed (pitch, yaw)
    defs = [
        ("jenny_lake_shore", (64027, 495634), None, None, (-12.0, -135.0)),
        ("sagebrush_flats", (562800, 0), summit, None, (-4.0, None)),
        ("forest_edge", (300000, 450000), jenny_east, 800.0, (None, None)),
        ("alpine_lake", (east[0] + 2500, east[1]), centre, 0.0, (None, None)),
        ("grand_teton_slope", (summit[0] + 120000, summit[1]), summit, 0.0, (None, None)),
    ]
    out = []
    for name, cam, target, target_up, (pitch, yaw) in defs:
        z = ground_z_cm(meta, raw, *cam) + EYE_CM
        if target is not None:
            dx, dy = target[0] - cam[0], target[1] - cam[1]
            if yaw is None:
                yaw = math.degrees(math.atan2(dy, dx))
            if pitch is None:
                tz = ground_z_cm(meta, raw, *target) + target_up
                pitch = math.degrees(math.atan2(tz - z, math.hypot(dx, dy)))
        out.append((name, f"{cam[0]:.0f},{cam[1]:.0f},{z:.0f},{pitch:.1f},{yaw:.1f}"))
    return out


if __name__ == "__main__":
    for name, view in views():
        print(name, view)
