# Wilderness

An explorable, mission-free national-park world in Unreal Engine 5: snow-capped
peaks, streams and lakes, forests, hot springs and geysers, wildlife, and a
first-person photo mode.

## Build plan

| Area | Approach |
| --- | --- |
| Terrain | Real USGS 3DEP elevation (public domain) of the Yellowstone/Teton region, converted to a 16-bit heightmap, 8–16 km across, World Partition landscape. A geyser basin is sculpted into a flat area. |
| Water | Lakes: shoreline meshes with a Single Layer Water material (depth colour, refraction, Lumen reflections), swimmable. Rivers and waterfalls to come. |
| Biomes | PCG graphs place forest, meadow, rock and snow by elevation and slope. Assets from Fab / Megascans. |
| Sky | Sky Atmosphere, volumetric clouds, Lumen; optional time-of-day. |
| Thermal features | Layered thermal-pool material (Grand Prismatic rings), Niagara steam, mud pots, geysers on randomized schedules. |
| Wildlife | Birds (soaring/flocking), squirrels in trees, bison herds (graze/wander), rare bears. Models and animations from Fab; behaviour in C++. |
| Player | First-person walk / sprint / swim. Photo mode: FOV, depth of field, exposure, hide HUD, high-res PNG capture. |

## Requirements

- Unreal Engine 5.8 (Epic Games Launcher)
- Windows: Visual Studio 2022 Build Tools (MSVC) and the .NET Framework 4.8 SDK
- Git LFS (`git lfs install`) — maps and assets are stored through LFS
- For the terrain tools: Python 3.12 and [uv](https://docs.astral.sh/uv/)

## Controls

WASD move · mouse look · Shift sprint · Space jump · walk into a lake to swim · **P** photo mode
(wheel zoom, `[` `]` aperture, F autofocus) · left click takes a photo,
saved to `Pictures\Wilderness`.

## Rebuilding the terrain

The Tetons map is generated from USGS elevation data. The generated heightmap and
lake data are committed in `SourceData/generated`, so `build_tetons.ps1` works
without the download; `prepare_terrain.py` is only needed to change them:

```powershell
cd Tools
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe numpy scipy tifffile imagecodecs pillow scikit-image
# download USGS_13_n44w111_20250122.tif (1/3 arc-second, from the USGS National Map)
# into SourceData\raw\, then:
.venv\Scripts\python.exe -I prepare_terrain.py
.\build_tetons.ps1        # ~30 min; needs a GPU (landscape edit layers merge on the GPU)
```

## Data and assets

Elevation: USGS 3D Elevation Program, 1/3 arc-second DEM tile n44w111 (public
domain). Marketplace (Fab) assets are not redistributable and are kept out of
this repository.

## Working on it

See [docs/HANDOFF.md](docs/HANDOFF.md) for the current state, test workflow,
known traps and roadmap.

## Layout

- `Source/` — C++ game module (player, photo mode, wildlife, geysers)
- `Content/` — Unreal assets
- `Tools/` — Python scripts: heightmap pipeline, editor build scripts
- `SourceData/` — downloaded elevation data (`raw/` is git-ignored)
