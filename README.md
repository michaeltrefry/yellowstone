# Wilderness

An explorable, mission-free national-park world in Unreal Engine 5: snow-capped
peaks, streams and lakes, forests, hot springs and geysers, wildlife, and a
first-person photo mode.

## Build plan

| Area | Approach |
| --- | --- |
| Terrain | Real USGS 3DEP elevation (public domain) of the Yellowstone/Teton region, converted to a 16-bit heightmap, 8–16 km across, World Partition landscape. A geyser basin is sculpted into a flat area. |
| Water | UE Water plugin: river splines, lakes, waterfalls. |
| Biomes | PCG graphs place forest, meadow, rock and snow by elevation and slope. Assets from Fab / Megascans. |
| Sky | Sky Atmosphere, volumetric clouds, Lumen; optional time-of-day. |
| Thermal features | Layered thermal-pool material (Grand Prismatic rings), Niagara steam, mud pots, geysers on randomized schedules. |
| Wildlife | Birds (soaring/flocking), squirrels in trees, bison herds (graze/wander), rare bears. Models and animations from Fab; behaviour in C++. |
| Player | First-person walk / sprint / swim. Photo mode: FOV, depth of field, exposure, hide HUD, high-res PNG capture. |

## Layout

- `Source/` — C++ game module (player, photo mode, wildlife, geysers)
- `Content/` — Unreal assets
- `Tools/` — Python scripts: heightmap pipeline, editor build scripts
- `SourceData/` — downloaded elevation data (`raw/` is git-ignored)
