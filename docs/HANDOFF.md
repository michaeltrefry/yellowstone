# Handoff — 2026-12-08

Built so far on a Windows box (UE 5.8.4, RTX GPU). Work continues on the user's
Mac, their primary machine. Nothing here has been opened on a Mac yet, so the
first job there is getting it to build and run (see *First steps on the Mac*).

## What exists

**Map `/Game/Maps/Tetons`** (the default game and editor map):

- **Terrain.** A 20.3 km × 20.3 km landscape built from real USGS 3DEP 10 m
  elevation data, centred at 43.80 N, 110.73 W. It covers Grand Teton, Mount
  Moran, Jenny / Leigh / String Lakes and the south end of Jackson Lake.
  - 8129² vertices at 2.5 m spacing, Z scale 432.82.
  - World Z = (elevation − 2000 m) × 100.
  - World Partition, with streaming **off**: the whole terrain stays loaded, which
    is about 260 MB of heightmap.
- **Terrain material.** `M_TetonTerrain` is a procedural Custom HLSL node: sage,
  meadow and dirt below; rock on steep ground and above about 2950 m; snow above
  about 3050 m on gentler slopes. There are no textures yet.
- **Sky.** Sun from the east (morning light on the Tetons' east face), Sky
  Atmosphere, volumetric clouds, real-time sky light, height fog with volumetric
  fog, and an unbound post-process volume.
- **Lakes.** 14 lakes: Jackson, Jenny, Leigh, and every alpine lake over
  0.03 km². Each is an `AWildernessLake`:
  - a flat StaticMesh triangulated from the shoreline polygon;
  - with `M_LakeWater`, a Single Layer Water material: depth absorption and
    scattering, refraction, Lumen reflections, and drifting ripples that fade
    with distance.
  - The lake beds are pre-carved into the heightmap.
- **Player start** on the east shore of Jenny Lake, facing Grand Teton.

**Player (`AWildernessCharacter`).** All input is created in code; there are no
input assets.

- Movement:
  - WASD, mouse look, Shift sprint (1000 cm/s, walking is 300 cm/s), Space jump.
  - Walkable slopes up to 50°.
- Swimming (`UWildernessMovementComponent`):
  - You are "in water" when inside a lake outline with the capsule centre below
    the surface. While in water the component hands the engine a brushless water
    PhysicsVolume, so the stock swimming physics runs.
  - You wade until the water is about 55% of your height, then swim.
  - Buoyancy 1.3 floats the eyes about 20 cm above the surface. If they dip under,
    the screen gets a green-blue tint.
- Photo mode (**P**):
  - tripod (movement locked);
  - mouse-wheel zoom, roughly 15–260 mm equivalent;
  - `[` `]` step the aperture through f/1.4–22;
  - F toggles autofocus (a line trace with eased focus).
- Shutter: left click or Enter. Photos are PNGs saved to `~/Pictures/Wilderness`
  (on Windows, `%USERPROFILE%\Pictures\Wilderness`).
- Safety nets:
  - The player is held in place until ground exists under the spawn point.
  - Falling below Z −500 m re-settles you on the ground.

**Test and automation command-line flags** (for `-game` runs):

| Flag | Effect |
| --- | --- |
| `-AutoPhoto -AutoPhotoDelay=N` | Take one photo after N s (default 12), quit at N+4. The log line `Wilderness photo: <path> at <loc> facing <rot>, FOV, <movement mode>` says where it went. |
| `-ViewFrom=X,Y,Z,Pitch,Yaw` | Start at that world point (cm), hovering. |
| `-ViewDrop` | With `-ViewFrom`: fall from there instead, for example into a lake to check swimming. |

Useful views:

- **Overhead of Jenny Lake:** `-ViewFrom=150000,600000,70000,-30,-130`.
- **Swimming in Jenny Lake, facing Teewinot / Grand Teton:**
  `-ViewFrom=-5900,404900,7500,-3,156 -ViewDrop`.
- **Landmarks:** their world coordinates are in `SourceData/generated/teton_terrain.json`.

## Layout

| Path | What |
| --- | --- |
| `Source/Wilderness/` | Runtime: character, movement/swimming, lake actor, game mode. Headers at the module root (exported via `PublicIncludePaths`). |
| `Source/WildernessEditor/` | `UWildernessBuildLibrary`, called from Python as `unreal.WildernessBuildLibrary`. It covers landscape import from .r16, streaming toggle, height sampling, and lake surface creation. |
| `Tools/prepare_terrain.py` | DEM GeoTIFF → `SourceData/generated/` (heightmap .r16, `teton_terrain.json` with landmarks and lake outlines, preview PNG). Finds lakes as hydro-flattened areas and carves their beds. |
| `Tools/make_test_heightmap.py` | 1/8-scale heightmap for quick tests. |
| `Tools/build_tetons.py` + `build_tetons.ps1` | Full map build (about 30 min). The .ps1 deletes the old map and lake meshes, then runs the .py in an unattended editor. **Windows only so far.** |
| `Tools/wilderness_water.py` | Water material + lake surfaces (shared by the build scripts). |
| `Tools/rebuild_water_material.py` | Rebuild only `M_LakeWater` (lakes reference it by path, no map rebuild needed). |
| `Tools/test_water.py` | 1/8-scale test map `/Game/Test/WaterTest` with Jenny + Leigh lakes (git-ignored). |
| `Tools/probe_tetons.py` | Read-only height probe of the saved map. |
| `Tools/build_starter_map.py` | Old flat starter map `/Game/Maps/Wilderness`. The build scripts start the editor on it so Tetons is never loaded while being deleted. |
| `SourceData/generated/` | Committed (LFS). Rebuild maps from it without the raw download. |
| `SourceData/raw/` | Git-ignored. The USGS tile `USGS_13_n44w111_20250122.tif` (1/3 arc-second, about 396 MB, public domain, from the USGS National Map downloader). Only needed to re-run `prepare_terrain.py`. |

## First steps on the Mac

1. **Get the repo.** Run `git lfs install`, then clone
   `https://github.com/michaeltrefry/yellowstone`. Maps, assets and the generated
   heightmap are all in LFS, about 550 MB.
2. **Install the engine and Xcode.**
   - Unreal Engine 5.8 from the Epic Games Launcher. It installs to
     `/Users/Shared/Epic Games/UE_5.8` by default.
   - The Xcode version the 5.8 release notes ask for.
3. **Build the editor.**
   - Either open `Wilderness.uproject` and accept the module rebuild prompt,
   - or run:
     `"/Users/Shared/Epic Games/UE_5.8/Engine/Build/BatchFiles/Mac/Build.sh" WildernessEditor Mac Development -Project="$PWD/Wilderness.uproject" -WaitMutex`
4. **Check the rendering settings.** `Config/DefaultEngine.ini` targets Windows
   DX12 / SM6 and turns on hardware ray tracing (`r.RayTracing`,
   `r.Lumen.HardwareRayTracing`).
   - Check what Metal supports on this Mac and UE 5.8.
   - Where hardware ray tracing isn't available, Lumen should fall back to
     software tracing. Confirm that reflections on the lakes still look right.
   - Add a `[/Script/MacTargetPlatform.MacTargetSettings]` section if needed
     (Metal SM6 for Nanite / Lumen / virtual shadow maps).
5. **Play it.** Run the game, swim in Jenny Lake, take a photo, and look at it.
   For scripted runs, the game binary is
   `UnrealEditor.app/Contents/MacOS/UnrealEditor <uproject> -game ...`.
6. **Port the Windows-only build scripts.**
   - Port `Tools/build_tetons.ps1` to a shell script. Its logic: find the
     engine, delete `Content/Maps/Tetons.umap`, the Tetons folders under
     `Content/__ExternalActors__/Maps` and `Content/__ExternalObjects__/Maps`,
     and `Content/Water/Lakes`. Then run the editor on `/Game/Maps/Wilderness`
     with `-ExecutePythonScript=Tools/build_tetons.py -unattended -nosplash`
     and rendering on.
   - The Python venv: `uv venv Tools/.venv --python 3.12`, then
     `uv pip install --python Tools/.venv/bin/python numpy scipy tifffile imagecodecs pillow scikit-image`.
     These packages are only needed for `prepare_terrain.py` and
     `make_test_heightmap.py`.

## Traps already hit (don't repeat)

- **`-nullrhi` landscape builds save flat terrain.** Edit layers merge on the GPU.
  The importer writes heights explicitly into edit layer 0 and calls
  `ForceUpdateLayersContent`. `build_tetons.py` checks Grand Teton, Mount Moran
  and the Jenny shore against the DEM, before and after the save.
- **Streaming.** With World Partition streaming on, the player spawned before the
  terrain streamed in and fell through it. Streaming stays off until foliage and
  HLODs arrive. When it comes back, use long loading ranges and HLODs.
- **The UE Water plugin was removed.**
  - Lakes created from code only rendered a small patch at their centroid,
    whatever was tried: factory spawn, spline broadcast, zone rebuild, smaller
    zone, water-info cvars.
  - Its auto-spawned `WaterBrushManager` clamped the whole terrain into a
    roughly 120 m band at save.
  - Don't bring it back for rivers without first testing it on the 1/8-scale
    map.
- **`MaterialEditingLibrary.delete_all_material_expressions` doesn't delete custom
  output nodes.** Rebuilding `M_LakeWater` left two Single Layer Water outputs,
  the material failed to compile, and the lakes rendered as the grey checker.
  `wilderness_water.py` now deletes every node explicitly.
- **`-ExecutePythonScript` editor runs exit with code 5 even on success.** The
  engine's self-test "Error" log lines cause it. Judge a run by the script's own
  log lines (`LogPython: Wilderness...`, `LogWildernessBuild`).
- **Every full map rebuild rewrites about 400 MB of LFS objects.** GitHub LFS
  quota is finite, so don't push map rebuilds casually.

## Known issues

- **Dark line on the water.** A thin dark diagonal line sometimes shows across
  the water near the horizon when swimming. Likely a reflection or triangulation
  edge artefact; not investigated.
- **Plain terrain.** The terrain is colour-only (no textures, grass or trees), so
  close up it looks like smooth felt.
- **Photos.** Captures are at window resolution. A high-res option
  (`HighResShot`-style) is still to do.

## Roadmap (agreed with the user, roughly in order)

1. **Mac bring-up** (above).
2. **Ground cover and forests.**
   - Real textures and PCG-placed grass, sagebrush, lodgepole pine,
     Engelmann spruce, aspen and rocks, by elevation and slope.
   - Re-enable streaming with HLODs.
   - Fab / Megascans assets are the natural source, but the repo is public. Decide
     with the user whether to make it private, or keep those assets out of git.
3. **Rivers and streams.** The Snake River, Cottonwood Creek, and the cascades
   from the canyons.
4. **Geyser basin.** Sculpt a flat thermal area with:
   - layered hot-spring pool materials (Grand Prismatic-style rings);
   - Niagara steam;
   - mud pots;
   - geysers erupting on randomized schedules.
5. **Wildlife.**
   - Birds soaring and flocking.
   - Squirrels in trees.
   - Bison herds that graze and wander.
   - Rare bears.
   - Behaviour in C++; models and animations from Fab.
6. **Polish.** Time of day, high-res photo capture, and footstep and ambient audio.
