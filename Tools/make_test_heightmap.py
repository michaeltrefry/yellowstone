"""Write a 1/8-scale copy of the Teton heightmap for fast landscape-import experiments.

teton_height.r16 (8129^2, 2.5 m) -> teton_height_small.r16 (1017^2, 20 m), same Z mapping.
"""

import json
from pathlib import Path

import numpy as np

GEN = Path(__file__).resolve().parents[1] / "SourceData/generated"
meta = json.loads((GEN / "teton_terrain.json").read_text())
n = meta["verts"]
full = np.fromfile(GEN / meta["heightmap"], dtype="<u2").reshape(n, n)
small = full[::8, ::8].copy()
assert small.shape == (1017, 1017), small.shape
small.tofile(GEN / "teton_height_small.r16")
print("min", small.min(), "max", small.max(), "jenny-ish sample", small[(n // 2 + 2066) // 8, (n // 2 + 337) // 8])
