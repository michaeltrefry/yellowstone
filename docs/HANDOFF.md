# Handoff — 2026-12-10

Started on a Windows box (UE 5.8.4, RTX GPU). Work now continues on the user's
Mac (Apple M5 Max), their primary machine: it builds and runs there on Metal SM6
with hardware ray tracing, Lumen and Nanite (see *Mac notes*).

## What exists

**Map `/Game/Maps/Tetons`** (the default game and editor map):

- **Terrain.** A 20.3 km × 20.3 km landscape built from real USGS 3DEP 10 m
  elevation data, centred at 43.80 N, 110.73 W. It covers Grand Teton, Mount
  Moran, Jenny / Leigh / String Lakes and the south end of Jackson Lake.
  - 8129² vertices at 2.5 m spacing, Z scale 432.82.
  - World Z = (elevation − 2000 m) × 100.
  - World Partition with streaming **on** for the forests and rocks only (see
    *Streaming and HLODs*). The whole terrain stays loaded (about 260 MB of heightmap),
    so distant peaks always show and the ground is always under the player.
- **Ground (WILD-5).** `MI_TetonTerrain` (an instance of `M_TetonTerrain`) blends four
  textured layers, grass, dirt, rock and snow, by slope, height, the vegetation class map
  and noise, and grows landscape grass: grass, wildflowers and sagebrush. Without the Fab
  textures it falls back to the earlier plain colours. See *Textured ground and grass*.
- **Ground relief (WILD-17).** Within 50 m of the camera the ground rises in real 3D
  relief (Nanite tessellation on a Nanite landscape). See *Close-up ground relief*.
- **Sky.** Sun from the east (morning light on the Tetons' east face), Sky
  Atmosphere, volumetric clouds, real-time sky light, height fog with volumetric
  fog, and an unbound post-process volume. The clouds cast moving shadows on the
  ground, grass and trees (WILD-16, see *Cloud shadows*).
- **Lakes.** 14 lakes: Jackson, Jenny, Leigh, and every alpine lake over
  0.03 km². Each is a UE Water plugin lake (`AWaterBodyLake`) in one
  `WaterZone` covering the map:
  - its spline follows the shoreline polygon;
  - geometric Gerstner waves, 0.5–6 cm each (a light breeze);
  - `MI_TetonLakeWater` / `MI_TetonLakeWater_LOD`, instances of the plugin's
    lake materials with less scattering, so deep water reads dark teal and the
    shallows lighter;
  - an `AWildernessLake` without a surface mesh over the same shoreline (labelled
    `<lake>_SwimArea`), which is what swimming uses.
  - The heightmap is shaped around each shoreline polygon (`Tools/terrain_shores.py`):
    a bank at least 10 cm above the water outside it, and a bed that slopes from the
    bank at 7° for 10 m (a beach; the waterline falls about 1 m inside the polygon)
    and then deepens (islands left alone). No lake sculpts the terrain in the
    editor.
- **Distant terrain (WILD-18).** Beyond the playable square the real land runs on to the
  horizon: one Nanite static mesh, `SM_DistantTerrain`, from USGS 100 m data out to
  99.6 km, then a smooth plain to 300 km, curved with the Earth. It has no collision;
  four blocking volumes (`MapEdge_*`) on the map's edges stop the player. Its colours
  come from the real land cover (LANDFIRE), and trees, rocks, grass and sagebrush carry on
  past the edge (WILD-24). See *Distant terrain*.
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
  - Buoyancy 1.3 floats the eyes about 20 cm above the surface. If they dip
    under, the plugin lake draws its surface from below and applies its own
    underwater post process. (Old mesh lakes, still used by `test_water.py`,
    get a green-blue tint instead.)
- Photo mode (**P**):
  - tripod (movement locked);
  - mouse-wheel zoom, roughly 15–260 mm equivalent;
  - `[` `]` step the aperture through f/1.4–22;
  - F toggles autofocus (a line trace with eased focus).
- Shutter: left click or Enter. Photos are PNGs saved to `~/Pictures/Wilderness`
  (on Windows, `%USERPROFILE%\Pictures\Wilderness`). The click that captures the mouse
  (the first click in Play-in-editor, or after switching back to the game window) only
  captures it: `DefaultViewportMouseCaptureMode=CapturePermanently` in `Config/DefaultInput.ini`.
- Play-in-editor: **Esc** stops play and leaves the editor's camera where the player stood,
  so the view still looks like the game but flies with no gravity and turns only while the
  right mouse button is held. **Shift+F1** frees the mouse without stopping play.
- Map (**M**, or the gamepad's View / Back button): a full-screen map that pauses the game;
  choose a point to go there, behind a short fade to black (see *In-game map*).
- Safety nets:
  - The player is held in place until ground exists under the spawn point.
  - Falling below Z −500 m re-settles you on the ground (or, over a lake, at its surface).

**Test and automation command-line flags** (for `-game` runs):

| Flag | Effect |
| --- | --- |
| `-AutoPhoto -AutoPhotoDelay=N` | Take one photo after N s (default 12), quit at N+4. The log line `Wilderness photo: <path> at <loc> facing <rot>, FOV, <movement mode>` says where it went. The seconds keep counting while the map pauses the game; a photo taken with the map open shows the map (with the UI) and its log line ends `map open, game paused, game time T s`. |
| `-MeasureFps=S` (with `-AutoPhoto`) | After the delay, measure the frame rate for S seconds, log `Wilderness fps: average A, 1% low L, worst frame W ms, ...`, then take the photo. Counts unpaused seconds like `-AutoPhoto`, so with the map open (`-MapOpen`) it measures the map's frames, not the world's. |
| `-ViewFrom=X,Y,Z,Pitch,Yaw` | Start at that world point (cm), hovering. |
| `-ViewDrop` | With `-ViewFrom`: fall from there instead, for example into a lake to check swimming. |
| `-ViewWalk=S` | With `-ViewDrop`: once on the ground, walk forward for S seconds (for photos taken while or after the camera moves). |
| `-MapOpen=S` | Open the map S game seconds after start (with `-AutoPhoto` at a later delay, the photo shows it). |
| `-MapTeleport=X,Y` | At `-MapTeleportAt=S` (default 8) open the map, put its cursor on world X, Y (cm) and confirm: the same code as a click. Logs `Wilderness: teleport ...` (where it landed and why: at the point, moved N m, or the fallback), the fade's `Wilderness: teleport fade: ...` lines (see *In-game map*) and, once settled and faded in (3 s or more later), `Wilderness: teleport result ...` with the distance from the chosen point, standing (floor slope) or swimming, and whether the capsule overlaps anything. Anything but two numbers (`12x,450000`, `1,,2`, an empty `-MapTeleport=`) logs an error and does not teleport. |
| `-MapTeleport=X,Y;X,Y;...` | Several teleports in one run (quote the argument for the shell): each one second after the previous one's result, then the game quits 2 s after the last result. Logs `Wilderness: scripted teleport N of M ...` before each. |
| `-MapTeleportGap=S` | With several points: confirm each S game seconds after the previous confirm instead, for example during the previous teleport's fade or hold. |
| `-TeleportPhotos` | Take a photo when each teleport's fade-in ends, and on the first teleport also half-way through the fade-out and the fade-in. Combine with `-AutoPhoto -AutoPhotoDelay=900` so mouse movement over the window cannot turn the camera (the chain quits first). |
| `-TeleportNotLoaded` | While a teleport fades, the streaming queries report "not loaded", so the hold runs into its timeout (`-SpawnWaitTimeout=s`, default 30). |
| `-TeleportFadeRadius=cm` | The radius the fade waits for after the player is set down (default 30000, 300 m; at or below the hold's 5000 the extra wait is off). |
| `-MapInputTest=mouse`, `=gamepad`, `=fade` or `=cancel` | With `-MapTeleport`: reach the point through simulated input instead (`mouse`, `gamepad`), check that input does nothing during the teleport fade (`fade`) or that closing the map reopened during the fade-out cancels the teleport (`cancel`); see *In-game map*. Uses only the first point (more log an error and are dropped). Logs `Wilderness map input test (...): PASS/FAIL ...` per step and `N passed, M failed`. `fade` and `cancel` quit when done; run them without `-AutoPhoto`, which blocks move and look input. |
| `-TeleportTraceMiss` | Treat every teleport's ground sweep as a miss, to test the fallback. |

The map's test flags (`-MapOpen`, `-MapTeleport`, `-MapTeleportGap`, `-MapInputTest`, `-TeleportTraceMiss`, `-TeleportPhotos`, `-TeleportNotLoaded`, `-TeleportFadeRadius`) are compiled out of shipping builds.

Useful views:

- **Overhead of Jenny Lake:** `-ViewFrom=150000,600000,70000,-30,-130`.
- **Swimming in Jenny Lake, facing Teewinot / Grand Teton:**
  `-ViewFrom=-5900,404900,7500,-3,156 -ViewDrop`.
- **Landmarks:** their world coordinates are in `SourceData/generated/teton_terrain.json`.

## Layout

| Path | What |
| --- | --- |
| `Source/Wilderness/` | Runtime: character, movement/swimming, lake actor, game mode, cloud shadows (`UWildernessCloudShadows`), Nanite landscape run-time settings (`UWildernessNaniteLandscape`). Headers at the module root (exported via `PublicIncludePaths`). |
| `Source/WildernessEditor/` | `UWildernessBuildLibrary`, called from Python as `unreal.WildernessBuildLibrary`. It covers landscape import from .r16, streaming toggle and streaming grid with HLOD setup, height sampling, mesh lake surfaces, Water-plugin lakes and their waves, Nanite on the landscape with skirts (`SetLandscapeNanite`) and the material Displacement input (`ConnectMaterialDisplacement`). |
| `Tools/prepare_terrain.py` | DEM GeoTIFF → `SourceData/generated/` (heightmap .r16, `teton_terrain.json` with landmarks and lake outlines, preview PNG). Finds lakes as hydro-flattened areas and carves their beds. |
| `Tools/prepare_vegetation.py` | LANDFIRE 2025 vegetation type map (30 m) → `SourceData/generated/teton_vegetation.png` (class map on the landscape grid, 10 m cells), `teton_vegetation.json` (legend, grid mapping, EVT → class table, lake check) and two preview PNGs. Fetches its two source files on the first run. See *Vegetation map*. |
| `Tools/make_test_heightmap.py` | 1/8-scale heightmap for quick tests. |
| `Tools/terrain_shores.py` | Carves lake beds and raises shore banks against the shoreline polygons. Called by `prepare_terrain.py`; run on its own it reshapes the existing generated heightmap (no raw DEM needed), and a second run changes nothing. Re-run `make_test_heightmap.py` after it. |
| `Tools/build_tetons.py` + `build_tetons.sh` (Mac) / `build_tetons.ps1` (Windows) | Full map build (about 30 min). The wrapper deletes the old map, then runs the .py in an unattended editor. |
| `Tools/wilderness_plugin_water.py` | Water-plugin lakes: zone, lakes, waves, and the look (material parameter overrides and wave settings at the top of the file). Shared by `build_tetons.py` and `test_water_plugin.py`. |
| `Tools/test_water_plugin.py` | 1/8-scale test map `/Game/Test/WaterPluginTest` with plugin Jenny + Leigh lakes (git-ignored). Delete `Content/Test/WaterPluginTest*` and its `__ExternalActors__` / `__ExternalObjects__` folders first. About 2 min. |
| `Tools/wilderness_water.py` | The older custom water: `M_LakeWater` and mesh lake surfaces. Still used by `test_water.py`; its lake naming is shared. |
| `Tools/rebuild_water_material.py` | Rebuild only `M_LakeWater`. |
| `Tools/test_water.py` | 1/8-scale test map `/Game/Test/WaterTest` with mesh Jenny + Leigh lakes (git-ignored). |
| `Tools/check_fab.py` | Fails if Fab / Megascans content or a built World Partition HLOD is committed (see *Keeping Fab content out of git*). Run it bare for the whole tree, or with `--staged`. Tests: `python3 Tools/test_check_fab.py`. |
| `Tools/nature_assets.json` + `nature_assets.py` | The Fab asset table: which model each kind of plant, rock and ground surface uses (see [FAB_ASSETS.md](FAB_ASSETS.md) for what is in use and what to add). Placement scripts take paths only from here. `Tools/check_nature_assets.py` (editor script) logs which kinds this checkout has; `build_tetons.py` logs the same at the start. Tests: `python3 Tools/test_nature_assets.py`. |
| `Tools/nature_placement.py` | Where every tree and rock goes (plain Python, numpy + Pillow) → `Saved/Nature/placement.bin`, and past the edge → `placement_band.bin` (WILD-24; needs `Saved/Distant/distant_mesh.bin`, so `build_tetons.sh` runs `distant_mesh.py` first); `--check-lakes` counts built instances inside lake outlines. Tests: `python3 Tools/test_nature_placement.py`. See *Forests and rocks*. |
| `Tools/ground_cover.py` | The ground maps (plain Python, numpy + Pillow) → `Saved/Ground/`: what the ground is made of and how dense each kind of grass grows, from the class map and the lake outlines; `--snow` prepares the Windswept Snow textures; `--check-lakes` tests a game run's grass against the lake outlines. Tests: `python3 Tools/test_ground_cover.py`. See *Textured ground and grass*. |
| `Tools/build_ground.py` + `build_ground.sh` | The terrain material (with the close-up relief), its instance, the ground maps' textures, the landscape grass types and Nanite on the landscape, with skirts against cracks between its proxies (called by `build_tetons.py`; the .sh rebuilds only the ground of a saved map, about 4 min for the Tetons, 6 min when it also builds the landscape's Nanite meshes, 1 min for the test map). |
| `Tools/build_nature.py` + `build_nature.sh` | Builds the forests and rocks into the open map from `placement.bin` (called by `build_tetons.py`; the .sh rebuilds only the nature of the saved map, about 3 min). |
| `Tools/build_cloud_shadows.py` + `build_cloud_shadows.sh` | The two cloud-shadow materials, `/Game/Terrain/M_CloudShadowMap` and `M_CloudShadowLight` (called by `build_tetons.py`; the .sh rebuilds only them, about 35 s). See *Cloud shadows*. |
| `Tools/bake_impostors.py` + `bake_impostors.sh` | Bakes the pines' octahedral impostors into `Content/FabImpostors/` (git-ignored) and makes their parent material `/Game/Nature/M_PineImpostor` (WILD-23; see *Pine impostors*). Runs from `-ExecCmds` with a tick callback, not `-ExecutePythonScript` (see *Traps*). Tests: `python3 Tools/test_bake_impostors.py`. |
| `Tools/check_nature.py` + `check_nature.sh` | Read-only check of the saved map's forests and rocks: counts, collision test, lake count. |
| `Tools/streaming.py` + `streaming.sh` | World Partition streaming setup (grid, loading range, HLOD layer, which actors stream). `build_tetons.py` and `build_nature.py` call it; the .sh applies it to a saved map without rebuilding. See *Streaming and HLODs*. |
| `Tools/build_hlods.sh` | Builds the map's HLODs locally (about 4 min). Run after every map or nature build, and once in a fresh clone. `build_tetons.sh` / `.ps1` run it at the end. |
| `Tools/prepare_distant.py` | USGS 3DEP 100 m download around the map (`SourceData/raw/distant/`) → `SourceData/generated/teton_distant*` (16-bit height PNGs at 100, 200 and 400 m cells, lake-share PNGs, `teton_distant.json`). Checks the grids against the playable heightmap. Tests: `Tools/.venv/bin/python -I Tools/test_prepare_distant.py`. See *Distant terrain*. |
| `Tools/prepare_landcover.py` | The land cover around the map (WILD-24): LANDFIRE 2025 EVT at 90 m (`SourceData/raw/distant/LF2025_EVT_90m_*.tif`, git-ignored) → `SourceData/generated/teton_distant_landcover*` (the nine classes at 100 m out to 99.6 km, and at 10 m over the map and 2.54 km around it). About 10 s. Tests: `Tools/.venv/bin/python -I Tools/test_prepare_landcover.py`. |
| `Tools/distant_mesh.py` + `distant_grids.py` | The distant terrain mesh (plain Python, numpy + Pillow only, about 12 s; `distant_grids.py` reads the height and land cover grids without `prepare_distant.py`'s heavier imports) → `Saved/Distant/distant_mesh.bin`, and the ground cover past the edge → `Saved/Distant/edge_cover.bin`. Tests: `Tools/.venv/bin/python -I Tools/test_distant_mesh.py` (about 10 s). |
| `Tools/build_distant.py` + `build_distant.sh` | `M_DistantTerrain`, `MI_DistantTerrain`, `SM_DistantTerrain` (built in C++ by `UWildernessBuildLibrary::BuildDistantTerrainMesh`), `DA_EdgeCover` (`BuildEdgeCoverData`), the `DistantTerrain` actor, the four `MapEdge_*` walls and the height fog's cutoff (called by `build_tetons.py`; the .sh runs `distant_mesh.py` and updates a saved map, about 1 min). |
| `Tools/make_map_image.py` + `import_map.py` / `import_map.sh` | The in-game map (WILD-19): the picture and data from `SourceData/generated` → `teton_map.png` / `.json` (plain Python, about 2 s), then imported as `/Game/Terrain/T_TetonMap` and `DA_TetonMap` (editor; `import_map.sh` takes about 20 s in all). `Tools/import_map.sh` runs both. Tests: `python3 Tools/test_make_map_image.py`. See *In-game map*. |
| `Tools/install_hooks.sh` | One-time setup, `sh Tools/install_hooks.sh`: installs a pre-commit hook that runs `check_fab.py --staged`. |
| `Tools/probe_tetons.py` | Read-only height probe of the saved map. |
| `Tools/test_views.py` + `view_check.sh` | The five fixed test views (Jenny Lake shore, sagebrush flats, forest edge, alpine lake, Grand Teton slope) and the check that photographs each and logs its frame rate, rendered off-screen at exactly 1920x1080 with vsync off (`Tools/view_check.sh [view]`, about 4 min). Report and per-view game logs in `Saved/ViewCheck/`. "1% low" is the frame rate at the 99th-percentile frame time. `EXTRA_CMDS='cvar value,...'` appends console commands to the run, to A/B a setting without editing config (`WARMUP` / `MEASURE` set the seconds). |
| `Tools/build_starter_map.py` | Old flat starter map `/Game/Maps/Wilderness`. The build scripts start the editor on it so Tetons is never loaded while being deleted. |
| `SourceData/generated/` | Committed (LFS). Rebuild maps from it without the raw download. |
| `SourceData/raw/` | Git-ignored. The USGS tile `USGS_13_n44w111_20250122.tif` (1/3 arc-second, about 396 MB, public domain, from the USGS National Map downloader). Only needed to re-run `prepare_terrain.py`. Also `landfire_evt/` (1.6 MB EVT clip) and `landfire_evt_table/` (0.3 MB attribute CSV), which `prepare_vegetation.py` downloads itself. And `distant/usgs_3dep_200km_100m.tif` + `.json` (16 MB, the 3DEP ImageServer export around the map for `prepare_distant.py`, public domain). |

## Vegetation map

`Tools/prepare_vegetation.py` turns the LANDFIRE 2025 Existing Vegetation Type map
(LF2025_EVT_CONUS, 30 m, public domain) into one of nine classes per 10 m cell of the
landscape. Plant and rock placement should read it, not elevation rules.

- **Rerun:** `Tools/.venv/bin/python -I Tools/prepare_vegetation.py` on the Mac,
  `Tools/.venv/Scripts/python.exe -I Tools/prepare_vegetation.py` on Windows (about 4 s).
  It needs only numpy and Pillow: `uv pip install --python <that python> numpy pillow`.
  On the first run it downloads, into `SourceData/raw/`:
  - an EVT clip from the LANDFIRE ImageServer (`lfps.usgs.gov/.../LF2025_EVT_CONUS/ImageServer/exportImage`),
    requested in the service's own projection (EPSG:5070, Conus Albers) with the box
    snapped to its 30 m cell edges, so the cells arrive unresampled;
  - the attribute table `LF2025_EVT.csv` from landfire.gov (the ImageServer has no
    raster attribute table).

  It projects each 10 m cell centre to EPSG:5070 itself (ellipsoidal Albers in the
  script) and takes the LANDFIRE cell it falls in. Rerun it after `prepare_terrain.py`.
- **Outputs** (`SourceData/generated/`):
  - `teton_vegetation.png`: 2032 × 2032, 8-bit palette; pixel value = class id; row 0
    north, column 0 west. Cell (row, col) covers landscape quads 4·row…4·row+3 and
    4·col…4·col+3, i.e. world X from −1 016 000 + col × 1000 cm, Y likewise.
  - `teton_vegetation.json`: the legend, that grid mapping, the source request, the
    classification rules, every EVT present with its class, rule and cell count, and the
    lake check.
  - `teton_vegetation_preview.png` (whole map) and `teton_vegetation_jenny_string.png`
    (Jenny and String Lakes at 10 m, doubled): classes over a hillshade, lake outlines
    from `teton_terrain.json` in white.
- **Why 10 m cells:** 8128 quads divide only by powers of two and 127, so 30 m (12 quads)
  doesn't fit. 10 m (4 quads) keeps each LANDFIRE cell edge within 5 m of where it is
  (their grid is turned about 9° against ours); 20 m would move edges by up to 10 m and
  thin out narrow willow strips.
- **Classes** (id, name; colour in the JSON): 1 lodgepole_pine, 2 spruce_fir, 3 aspen,
  4 sagebrush, 5 meadow, 6 willow_wetland, 7 bare_rock, 8 snow, 9 water. Shares of the
  map: sagebrush 25%, bare rock 24%, water 16%, spruce-fir 12%, lodgepole 10%, meadow 7.5%,
  willow/wetland 3.6%, snow 0.6%, aspen 0.5%.
- **Roads and buildings:** the game has none, so developed EVTs (EVT_PHYS starting
  "Developed": roads, buildings, urban vegetation) get no class. On the 30 m cells, before
  sampling, each takes the most common land class (not water) in the 5 × 5 cells around
  it, repeated until none is left. That fills 2.2 km² (0.54% of the map), mostly
  sagebrush and lodgepole, so the road stripes are gone from the map.
- **How EVTs become classes:** `CLASS_RULES` at the top of the script match EVT_NAME,
  EVT_LF or EVT_PHYS with regular expressions, first match wins; no numeric codes. Rules
  marked as a proxy are stand-ins, and the run lists every EVT over 0.5% of the map that
  a proxy rule caught. Now: Douglas-fir (3.2%) and whitebark-pine parkland (1.8%) →
  spruce_fir; cottonwood riparian woodland (2.0%) → willow_wetland; montane deciduous
  shrubland (0.75%) → sagebrush. Alpine and subalpine shrubland → meadow.
- **Checks on the downloads:** the TIFF signature and the CSV header (VALUE, EVT_NAME)
  are checked before a download is saved and again when a saved file is reused, and the
  raster must be EPSG:5070 with exactly the requested corner and size. If one fails, the
  script stops and names the file to delete.
- **Lake check:** LANDFIRE water against the lake outlines (IoU within 200 m of each
  lake): Jenny 0.96, Leigh 0.92, Jackson 0.83. Shifting the water by whole cells
  (±30 m) raises the all-lake IoU by at most 0.0004, so the two line up to within a cell.
  Smaller lakes score 0.33–0.85, because the 30 m cells overhang their edges and the DEM
  outlines miss parts of String Lake and of Jackson Lake's bays; in every lake, water
  covers 94–100% of the outline. Water also lies outside the outlines: 12 km² is
  more than 30 m from any outline, 7 km² of it within 500 m of a lake. That is the Jackson
  Lake shore at a higher pool than the DEM's, String Lake and Jackson Lake bays the DEM
  outlines miss, and elsewhere the Snake River and ponds. The terrain has no water
  there, so placement should treat water cells outside the lake outlines as bare shore.

## Forests and rocks (WILD-6)

The Tetons map has lodgepole pine, Engelmann spruce (drawn with the lodgepole meshes for
now, see [FAB_ASSETS.md](FAB_ASSETS.md)), aspen groves, boulders, scree and cliff rock,
placed from the vegetation map, the terrain's slope and height, and the lake outlines.

**How it is built: two steps.**

1. `Tools/nature_placement.py` (plain Python with numpy and Pillow, about 6 s) decides
   where every tree and rock goes and writes `Saved/Nature/placement.bin` (one record per
   instance: position, rotation, scale, sink, mesh variant, full-size or sapling) and
   `placement.json`. A fixed seed makes a rerun give the same forest. The rules are in
   its docstring and the `RULES` table at the top: a jittered grid per kind (one
   candidate per spacing × spacing square, kept with a probability), low-frequency noise
   for patchy stands and aspen groves, and class lookups up to 6 m off so stand edges are
   ragged instead of 10 m stairs. Trees stand upright with a random yaw; rocks get a
   random yaw and are tilted to the terrain normal and sunk into it.
2. `Tools/build_nature.py` (editor) turns the records into instanced meshes. The map is
   cut into 1270 m cells (the landscape's own streaming-proxy grid, 16 × 16); each cell
   with anything in it is one actor, `Nature_<row>_<col>` in the `Nature` folder (tag
   `WildernessNature`), with one hierarchical instanced static mesh component per mesh
   (`UWildernessBuildLibrary::AddMeshInstances`, which also snaps each instance to the
   terrain height). Meshes come only from `Tools/nature_assets.json`; a kind or mesh this
   checkout lacks is left out with a log line, so a clone without the Fab packs still
   builds and plays.

Why this and not PCG: the placement is ordinary, unit-tested Python that reads the same
PNG and JSON as the rest of the pipeline and runs in seconds, and its output is a plain
file anyone can inspect. The result is still partitioned: World Partition saves each cell
as its own external actor, so the cells stream and get HLODs like any other actor (see
*Streaming and HLODs*). A PCG graph would be a binary asset in git, would need the
class map imported as a texture, and would regenerate on load or need its own bake step.

**Rules and densities** (full map: `python3 Tools/nature_placement.py` prints the counts):

| Kind | Where | Count | Density |
|---|---|---|---|
| lodgepole_pine | lodgepole cells; thinning from 25° to none above 40° | 729,000 + 72,000 saplings | 170 trees/ha |
| engelmann_spruce | spruce-fir cells; more on north slopes, thinning above 2950 m to a few near 3250 m | 473,000 + 59,000 saplings | 98 trees/ha |
| aspen | aspen cells, in groves | 22,400 | 103 trees/ha |
| aspen_young | around and under the groves | 35,100 | 160/ha |
| boulders | bare rock under 45°, plus a few on any land | 90,800 | |
| cliff_rock | bare rock over 30°, tilted to the slope | 19,400 | |
| scree | 15–42° ground within 40 m of a cliff (over 45°) | 463,000 | |

Nothing goes on water cells (outside the lake outlines they are bare shore), on snow, or
inside a lake outline (exact point-in-polygon test); trees also keep 4 m from the shore.

**Collision (E5).** The visual meshes never collide. Each full-size tree, boulder and
cliff rock gets a hidden cylinder (`/Engine/BasicShapes/Cylinder`, `BlockAll`) in a
separate component per visual mesh: the trunk for trees (15–28 cm radius at scale 1:
aspen 15, lodgepole 18, spruce 28; 4 m tall), 85% of the rock's bounds for rocks.
Saplings and scree get none. The cylinder is an engine mesh, so it would load even where
the visual Fab mesh is missing (a clone without the packs) and block as an invisible wall.
Each cell therefore carries a `UWildernessNatureCollision` component
(`Source/Wilderness/WildernessNatureCollision.h`) that pairs every collider component with
its visual mesh's component and, at BeginPlay (so also for cells streamed in later), turns
off the colliders whose mesh did not load.

**Near and far.** Full-size pines (and the spruce that use them) draw the pack's
billboard meshes from `BILLBOARD_START_M` (20 m) and their full meshes out to
`NEAR_END_M` (55 m), so between 20 and 55 m both draw: with
`r.Nanite.MaxPixelsPerEdge=4` the full meshes lose most of their needles from about
20–25 m, and the billboards fill the crowns out again while the full meshes still give
trunks and branches (WILD-21; a clean switch at 20 m looked flat). The near limit is the
billboards' min draw distance (`instance_min_draw_distance`, not the start cull distance;
see *Traps*). Out to `TOP_CARD_M` (120 m) each billboard draws from a second component
(the "band") whose horizontal top card (material slot `Top_baked`) is drawn with our own
invisible material `/Game/Nature/M_HiddenCard` (masked, opacity 0; `build_nature.py`
makes it): from the ground that card reads as a flat disc across the trunk. Past 120 m
the billboards keep it. Where an impostor of the near mesh is baked (see *Pine impostors*
below, WILD-23), the impostor replaces the far billboard from `IMPOSTOR_START_M` (55 m)
and the band (the "cards" component) stops there too. The band and the cards cast
shadows but stay out of ray tracing and the distance fields. For the band the far
billboards are there instead. For the cards nothing is: the impostors stay out too (see
*Pine impostors*), so past 55 m no part of an impostor pine is in ray tracing or the
distance fields. `build_nature.py` warns if a pine billboard has no `Top_baked` slot (its
card would show again). Only the far component goes into the HLOD merge
(`streaming.hlod_use`); saplings of tree kinds stop drawing at
`SAPLING_END_M` (35 m) and get no billboard; boulders, scree and cliff rock stop at their
`cull_m`. Every billboard draws until its cell streams out (`FAR_THIN_KEEP` = 1.0); before
streaming (WILD-6) only 20% of them drew past `FAR_THIN_M` (800 m), picked by a hash of
position, to save frame time. Every component with an end distance
also gets a component cull distance of that plus ¾ of a cell. Settings are at the top of
`build_nature.py`. Every visual is a hierarchical instanced mesh: a plain instanced
mesh drawn without Nanite ignores the per-instance cull distances (see *Traps*). The trees
and billboards are Nanite meshes; the Granite Formations rocks are not (the pack has Nanite
off), which works because their components are hierarchical. `Config/DefaultEngine.ini` sets `r.Nanite.MaxPixelsPerEdge=4` (default 1): the
dense pine foliage within 70 m (the near range when measured) cost about 13 ms per frame at the default and about 3 ms
at 4; needles read slightly lighter.

**Pine impostors (WILD-23).** From a hillside or a summit the billboards' crossed cards
read as flat green paper lying at angles. Past 55 m each full-size pine now draws as an
octahedral impostor: one quad whose material shows the real mesh as seen from the camera's
direction. `Tools/bake_impostors.sh` (an editor run, about 30 s per mesh) renders each of the
five full-size lodgepole meshes from 144 directions on a hemi-octahedral 12 × 12 grid (horizon
to straight down) into `Content/FabImpostors/<mesh>/`: a 2048² colour texture (square root of
the base colour), a 2048² texture with each picture's normal (RG) and coverage (B), a quad mesh
(Nanite, the tree's bounds, normal along the tree's local +Y) and a material instance. That
folder is made from Fab meshes, so it is git-ignored (see [FAB_ASSETS.md](FAB_ASSETS.md));
the parent material `/Game/Nature/M_PineImpostor` is our own and committed (the script makes
it). `build_nature.sh` and `build_tetons.sh` run the bake first for meshes not baked yet;
`IMPOSTOR_REBAKE=1` rebakes, `IMPOSTOR_MESHES=a,b` bakes only those (a name that is not a
full-size pine mesh of the checkout fails the run), `IMPOSTOR_DEBUG=1` also writes the
captures to `Saved/Impostors`. `NATURE_IMPOSTORS=0 Tools/build_nature.sh` (or
`build_tetons.sh`) skips the bake and builds the old billboards instead.

- When an impostor is used: `bake_impostors.check_impostor` (the rule is `impostor_problem`)
  wants the quad, its material instance, the quad's material slot 0 set to that instance,
  and the instance reading its own two atlases. A quad still on the parent material reads
  the engine's black placeholder atlases, coverage 0, and its trees would vanish. The bake
  saves the textures, then the instance, then the quad with the instance already set, checks
  every save and checks the result; `build_nature.py` (`find_impostors`) uses an impostor only
  when the check passes, else keeps that mesh's billboards and logs a warning naming it; its
  log line per kind counts the impostors actually used. A later bake redoes a mesh that fails
  the check.
- The bake cannot hang a build: any error in the script logs `Wilderness impostors: FAILED`
  and quits the editor, and `bake_impostors.sh` stops the editor after `IMPOSTOR_TIMEOUT_S`
  (default 2400 s) and fails. The build scripts then go on with billboards.
- `M_PineImpostor` is rebuilt and saved only when it is missing, when `material_hash()` (its
  HLSL, constants and `build_material` code) differs from the hash in its
  `WildernessImpostorHash` metadata tag, or on `IMPOSTOR_REBAKE=1`. A run with nothing to bake
  leaves the committed asset untouched; after changing the material code, commit the asset
  the next bake saves.

- How the bake works: all 144 copies of the mesh stand in one grid, each turned so its view
  direction faces one orthographic scene capture (8192², about 2 cm a pixel, so Nanite keeps
  the needles; `r.Nanite.MaxPixelsPerEdge 1` during the bake), which renders base colour,
  normals and depth in one go. A shader pass shrinks that to 2048², averaging the covered
  pixels and spreading colour into the empty ones.
- How it draws: the material's vertex stage (world position offset) finds the tree's centre
  from the quad corner, turns the quad to face the camera (in a shadow view, the light), and
  sizes it to the tree seen from that elevation, with a margin for perspective. The pixel
  stage blends the three pictures nearest the view direction, each read where the view ray
  crosses that picture's plane, and lights the result with the baked normals. The quad's
  normal gives the tree's yaw, so the merged HLOD meshes (no instance transform) turn the
  same way; there the tree's scale reads as 1 and its quad comes out a parallelogram (see
  *Known issues*).
- The impostor component: no world position offset cut-off (`world_position_offset_disable_distance`
  stays 0), `ShadowCacheInvalidationBehavior` Rigid (the shadow faces the light, which does
  not move), out of ray tracing and the distance fields (they would see the stored quad, a
  flat card). It is the far component the HLODs merge (`streaming.hlod_use`), so the 223 HLODs
  are merged impostors.
- Checked against the full mesh (silhouettes from 18 directions, horizon to 60° down,
  orthographic and perspective): overlap 0.70–0.94 of the union, against 0.35–0.64 for the
  mirrored impostor, so the yaw and handedness are right. Patch coverage against the
  billboards, seen from 20° down: 0.86 of the billboards' pixels at 300 m, 0.77–0.84 out to
  the equivalent of 4.8 km.
- Photos (`Saved/WILD23/`, not in git): `before_60m.png` / `after_60m.png` (60 m above the
  stand at 574800,-24000, `-ViewFrom=574800,-24000,15395,-35,30`), `before_200m.png` /
  `after_200m.png` (`29395,-40,30`), `before_1200m.png` / `after_1200m.png` (1.2 km up, the
  HLOD range), and `before_` / `after_forest_edge.png` and `_sage.png` (sagebrush_flats).

**Rerun and check.**

- Full map rebuild: `Tools/build_tetons.sh` runs the placement first and builds the
  nature at the end (`build_tetons.ps1` likewise).
- Nature only, keeping terrain, sky and lakes: `Tools/build_nature.sh` (about 3 min; it
  rewrites the nature cells' external actors, roughly 600 MB of LFS data). Then rebuild
  the HLODs: `Tools/build_hlods.sh`.
  `NATURE_KINDS=boulders,scree` builds only those kinds, `NATURE_REGION=xmin,xmax,ymin,ymax`
  (cm) only that area, for quick tests; neither is for a committed build.
- `Tools/check_nature.sh`: read-only check of the saved map. It logs the instance count of
  each kind, runs the collision test (the player's capsule swept through 40 samples of
  each kind; full-size trees, boulders and cliff rock must block, saplings and scree must
  not; where a visual mesh is missing, its turned-off colliders must not block) and counts
  the instances inside lake outlines (must be 0). Exits non-zero if either check fails, or
  if a kind whose meshes the checkout has has no instances (so a map built with
  `NATURE_KINDS` or `NATURE_REGION` that leaves a kind out fails it).
- Unit tests: `python3 Tools/test_nature_placement.py` (synthetic map: lakes, shore margin,
  stand bounds and density, rock tilt, upright trees, saplings, determinism; and, on the
  committed `SourceData/generated`, landmark heights within 10 m and lakes reading water).
- **Committing a rebuilt map.** During a feature, rebuilt map binaries (`Content/Maps`,
  `Content/__ExternalActors__`, `Content/__ExternalObjects__`, the generated
  `Content/Terrain` assets and the lake assets) stay uncommitted: commit only code, tools,
  config and docs. The map is rebuilt and committed once, in the feature's final commit
  (for the ground-cover feature, WILD-8), so the LFS data is written once. Stage by
  explicit path, never `git add -A`, and include every generated `Content/Terrain` asset
  the map references (`MI_TetonTerrain`, `M_TetonTerrain`, `T_GroundLayers`,
  `T_GroundCover`, `T_TerrainDefault_Masks`, `Terrain/Grass/LGT_*`, and the distant
  terrain's `M_`/`MI_`/`SM_DistantTerrain` and `DA_EdgeCover`): without them a fresh
  clone draws the landscape with the default checker and grows no grass. They hold only
  paths to Fab assets, no Fab data. Built HLOD packages stay out (`check_fab.py`).

## Streaming and HLODs (WILD-7)

**What streams.** Only the 245 nature cells. `Tools/streaming.py` sets the map's World
Partition grid to 1270 m cells (one per nature cell) loaded within 1.5 km of the player
(`LOADING_RANGE_M`), and makes every other actor (terrain proxies, lakes, sky) always
loaded. A cell past that range shows as its HLOD: one Nanite mesh merged from the cell's
far trees (pine impostors since WILD-23, other kinds' billboards), keeping their own materials, plus its aspens as instances (too detailed
to merge). Colliders, full-size trees, saplings and rocks are left out of the HLODs; they
stop drawing well inside 1.5 km anyway. The HLOD layer is the map's own
`Tetons_HLODLayer_Merged`, set to *Merged Mesh*; the HLOD grid uses 2540 m cells loaded
everywhere (32 km). Instances in the scene drop from about 3.2 million to the cells near
the player plus 223 HLODs.

**Build the HLODs locally; never commit them.** They are made from Fab meshes (E1), so
they are not in git, and a fresh clone has none:

    Tools/build_hlods.sh                  # after cloning, and after every map or nature build
    Tools/build_hlods.sh -DeleteHLODs     # remove them

It takes about 4 minutes and needs a GPU (no `-nullrhi`). `build_tetons.sh` / `.ps1` run it
at the end; `build_nature.sh` and `streaming.sh` do not, so run it after them. Without
HLODs the map still opens and plays, with no forest past 1.5 km.

**Where they land.** Each HLOD is an external actor package under
`Content/__ExternalActors__/Maps/Tetons/<x>/<xx>/`, among the map's other actors, with
its merged mesh inside the same package; the build
also adds two actor-folder packages under `__ExternalObjects__`. The names are hashes, so
`.gitignore` cannot match them: after a build `git status` lists about 223 untracked
`.uasset` files there. `Tools/check_fab.py` rejects them by class (`WorldPartitionHLOD`),
so the pre-commit hook stops them; when committing a rebuilt map (WILD-8), stage the map's
own packages and leave these out.

**Spawning.** The player is held without gravity (`MOVE_None`) until World Partition
reports every cell within 50 m of the spawn point loaded and activated
(`AWildernessCharacter::IsWorldLoadedAround`, a `UWorldPartitionSubsystem::IsStreamingCompleted`
query), then set on the ground; a `-ViewFrom` view waits the same way before it flies or
drops. They log `Wilderness: spawn ...`, then `Wilderness: held at Z=..., ground hit (<actor>) ...; landing ...; settled at ...` (also
after a map teleport) or `Wilderness: view ... ground hit Z=...` (`LogTemp`, Display). The check runs every 0.1 s. After 30 s (`-SpawnWaitTimeout=s`) it logs
a warning, `... were not all activated after ...; falling back to the ground trace alone`,
and sets the player on whatever ground the trace finds. To test that, give a radius past the
loading range, which never completes: `-SpawnWaitTimeout=2 -SpawnStreamingRadius=10000000`. The collision guard (`UWildernessNatureCollision`) runs at each
cell's BeginPlay, so also for cells that stream in later.

**On a Mac.** Of the HLOD types, only *Instancing* and *Merged Mesh* build: *Approximated
Mesh* needs the GeometryProcessingAdapters module, which ships for Windows only (the
builder crashes with a null access in `UHLODBuilder::Build`), and *Simplified Mesh* needs
the ProxyLOD plugin, also missing ("No mesh reduction module available").

## Textured ground and grass (WILD-5)

**Layers.** The terrain material (`Tools/build_ground.py`, one HLSL node) has four layers,
each a Fab texture set from `Tools/nature_assets.json`: grass (Granite Formations steppe
grass), dirt (dry soil), rock and snow (Megascans Windswept Snow). Where they go:

- rock on slopes steeper than about 45°, above the treeline (about 2950 m) and on bare-rock cells
  of the class map;
- snow above the snowline (about 3050 m) and on snow cells, on gentle slopes only;
- elsewhere grass or dirt, by how grassy each class is (meadow, wetland, aspen grassy;
  forest floor mostly soil) with 8 m noise for patches; the Snake River's gravel bars
  (water cells outside the lake outlines) are bare, damp soil;
- under the lodgepole and spruce-fir forest (and partly aspen) the soil is needles and
  duff: dark red-brown in darker patches of litter, about a third as bright as the open
  soil (the forest share is the alpha of `T_GroundCover`). This only reads with
  `r.AutoExposure.IgnoreMaterials=1` (`Config/DefaultEngine.ini`): by default the
  auto-exposure measures surface colour, so a frame full of dark forest floor was
  brightened until the duff looked like pale sand. With the setting it measures the light
  instead; the open views look the same either way.

The class map arrives as `T_GroundLayers` (from `Saved/Ground/ground_layers.png`, made by
`Tools/ground_cover.py`), blurred over about 15 m so classes fade into each other. Where two
layers meet, the textures' heights decide (the higher one wins over 0.25 of height), so
grass fills the low ground between stones instead of a soft fade; farther away the
blend softens, since the detail is too small to see.

**No visible repeat.** Up close each layer is sampled three times at random offsets
(stochastic tiling on a triangle grid); past about 60 m once, at a six times larger scale.
Noise at 40 m and 450 m varies the colour. Steep rock is projected from three sides
(triplanar, 4 m tiles), so cliffs are not stretched.

**Blurred stripes up close (fixed).** The Granite Formations textures are made tileable
by mirroring and blurring a band about 40 texels wide along their edges. Tiled at 2.5 m,
that band showed as blurred stripes 15 cm wide on the ground. A stochastic tap within
3.5% of its texture's edge now gives way to the other two. The single far tap and the
triplanar rock still cross the band, but at their distance the mips hide it. The texture
coordinates also come from the world position wrapped to 120 m in double precision
(`UVWrapM`, a whole number of every tile size; the build checks this): far from the map
origin a float position is only good to about a millimetre, a texel of the near textures.

**Rock at cliff scale.** From a few hundred metres the 4 m rock texture is down to its
small mips and the 10 m elevation data is smooth, so cliffs read as grey clay. The rock
layer adds, in the same HLSL: the rock texture again at 40 m tiles (its shading, its
height as dark cracks, and its normal at twice the strength), horizontal strata 3.5 m
apart bent by noise, light and dark rock in patches of about 30 m, and streaks down
steep faces. The near normal map is 1.6 times as strong. These are parameters on the
material (`RockMacroTileM`, `RockMacroAmount`, `RockStrataM`, `RockNormalStrength`).

Each texture's colour is moved to the
earlier plain colour of its ground (sage, soil, grey granite): the Granite Formations sets
are a bright desert, and the Tetons are not.

**Why not the Granite Formations material functions.** The kit has functions for all of this
(`MF_LS_HeightBlend2`, `MF_Landscape_TextureBombing`, `MF_LS_SlopeSurface`, triplanar
sampling, `MF_LS_RGBAColorVariation`). A material that calls a function from a missing pack
does not compile, and a fresh clone would show the checker material on the whole terrain.
The HLSL node implements the same techniques itself.

**Fresh clone.** `M_TetonTerrain`'s texture parameters default to engine textures (black
base colour); `MI_TetonTerrain` sets the Fab ones this checkout has. A layer whose base
colour reads black (its last mip) draws in the plain colours; with no Fab textures at all
the terrain looks exactly as before WILD-5.

**Grass.** Landscape grass types in `/Game/Terrain/Grass/` (`LGT_Grass`, `LGT_Wildflowers`,
`LGT_Sagebrush`), one variety per mesh in the table's grass, wildflowers and sagebrush
kinds. Unreal grows them around the camera from the material's grass output: the density
map `T_GroundCover` (`Saved/Ground/ground_cover.png`), thinned on rock, snow and steep
ground and patchy at 15 m, and nothing grows where snow shows. They never collide, and
they stop drawing at 50 m (grass), 35 m (flowers) and 100 m (sagebrush). None cast
dynamic shadows (contact shadows only), and their wind stops past 15 m; in an A/B at
sagebrush_flats each of these saved about 0.3 ms of GPU time (see "Frame rate"). Densities, heights and
distances are `GRASS_KINDS` at the top of `build_ground.py`. Kinds without meshes in this
checkout grow nothing.

**Not in the lakes.** The density map is exactly zero on every 10 m cell that a lake
outline reaches into and four cells around it (`LAKE_CLEAR_CELLS`; the 14 outlines from
`teton_terrain.json`, not the class map's water cells). The material reads the map
bilinearly, so what it samples is zero at least 35 m outside every outline (two cells gave
only about 16 m). That margin also covers the grid Unreal evaluates the grass on: 2.5 m
between vertices on the Tetons and 20 m on the 1/8 test map, where a vertex up to 28 m
from a lake point still feeds it. `test_ground_cover.py` checks every lake: nothing
inside, and nothing within 20 m outside. A game run with `-AutoPhoto -GroundCoverCheck`
checks the grass it grew: it counts the grass components that would block the player
(query collision on and Block to the Pawn channel; expected 0), sweeps the player's
capsule through sampled plant clusters against each grass component alone (expected:
nothing blocks), fails if it found no grass at all, and writes the plant clusters to
`Saved/Ground/cover_clusters.*`; then

    Tools/.venv/bin/python Tools/ground_cover.py --check-lakes

counts the clusters inside a lake outline (expected 0; it also fails if the file holds no
clusters). `-GroundCoverCheckCollide` turns collision on for every grass component before
the check, to show that the check then fails. Grass components keep no
per-plant positions, only clusters of up to ~50 plants with their bounds, so a few
clusters of sparse flowers or shrubs straddle a shore; that is not a plant in the water.

**Rebuild.** `Tools/build_ground.sh` (the Tetons, about 4 min) or
`GROUND_MAP=/Game/Test/WaterPluginTest Tools/build_ground.sh` (the 1/8 test map, about
1 min; it has the same world size, so ground and grass look the same). A game run on the
test map grows no grass unless it adds `"-ExecCmds=grass.GrassMap.UseRuntimeGeneration 1"`
(the Tetons grows it without; I have not found why). With it, the ground check runs there:
`... /Game/Test/WaterPluginTest -game -ViewFrom=300000,450000,11000,-10,162.8 -ViewDrop
-AutoPhoto -GroundCoverCheck "-ExecCmds=grass.GrassMap.UseRuntimeGeneration 1"` passes
(19 grass components, about 430,000 plants, 0 inside a lake), and fails with
`-GroundCoverCheckCollide` added (19 of 19 components blocking). Turning collision on
after the grass is grown creates no per-plant bodies, so the capsule sweeps still hit
nothing; the failure comes from the collision-response count. `build_tetons.sh` /
`.ps1` run it as part of the full build. On the test map, `NATURE_MAP=/Game/Test/WaterPluginTest
Tools/build_nature.sh` grows its forest: the builds save a map under `/Game/Test/` (with its
external actors and HLOD layers) only when that map is the one being built, and never a
Fab pack folder.

## Cloud shadows (WILD-16)

The engine's cloud shadow map is off (`r.VolumetricCloud.ShadowMap=0`, about 3 ms, see
*Frame rate*). The game draws its own, cheaper cloud shadows instead. They dim only the
sun's direct light, on everything the sun lights: terrain, grass and trees. Pack materials
need no edits.

**How it works.** `UWildernessCloudShadows` (`Source/Wilderness/WildernessCloudShadows.*`)
is a world subsystem in game and PIE worlds.

1. At BeginPlay it finds the sun (atmosphere sun light 0) and the volumetric cloud. It
   copies the cloud material's layout, noise, wind, coverage and density parameters and
   textures into a dynamic instance of `/Game/Terrain/M_CloudShadowMap`. If either is
   missing, or goes away later (streamed out), the shadows turn off and it looks again
   about once a second.
2. Every 0.1 game seconds it draws that material into a 512 x 512 render target
   (RGBA16f). The target covers 40 km x 40 km of the plane Z = 0, in sun-ray space: each
   texel holds the light that gets through the cloud layer along one sun ray, from a
   16-step march through the layer (5–15 km). The march uses the cloud material's own
   density formula, textures and wind, so the shadows sit under the clouds and move with
   them. The window is centred where the camera's sun ray meets Z = 0, snapped to whole
   texels.
3. `/Game/Terrain/M_CloudShadowLight` is the sun's light function. For each lit point it
   follows the sun ray down to Z = 0 and reads the render target there. It fades to no
   shadow over the outer 10% of the window.

`Tools/build_cloud_shadows.py` (or `.sh`, about 35 s) builds both materials;
`build_tetons.py` calls it. The game loads both by path, so `Config/DefaultGame.ini`
always cooks `/Game/Terrain` for packaged builds. The cloud material's density formula is copied by hand into
`CLOUD_HLSL` there: if the sky's cloud material changes, change that too.

**Off switch.** The console variable `wild.CloudShadows` (default 1). Set it to 0, live or
in `-ExecCmds`, and the sun loses its light function and gets its own light-function
fade distance and disabled brightness back. Use it for A/B runs, for example
`EXTRA_CMDS='wild.CloudShadows 0' Tools/view_check.sh sagebrush_flats`.

**Cost.** Interleaved CSV runs at sagebrush_flats, 5 pairs each, 8 s measured after 15 s
(GPU frame ms, median of the frames under 20 ms; see the note below):

| Shadow map redraw | On | Off | Difference |
|---|---|---|---|
| Every frame (first version) | 11.38, 11.56, 11.60, 11.72, 11.63 (mean 11.58) | 11.20, 11.17, 11.21, 11.26, 11.27 (mean 11.22) | +0.36 ms |
| Every 0.1 s (shipped) | 11.34, 11.30, 11.35, 11.46, 11.31 (mean 11.35) | 11.17, 11.28, 11.28, 11.32, 11.26 (mean 11.26) | +0.09 ms |

Light function alone (no redraws) measured 11.25 ms against 11.24 ms off (one run each); the shadow-map
draw is the cost. Other jobs on this Mac used the GPU during these runs: 16 of the 20 runs
had several seconds of 100–300 ms frames, on and off runs alike. When that stretch covered
the second half of a run, its plain median went to 81–88 ms (two on runs). The median of
frames under 20 ms leaves those stretches out.

**Where shadows show.** They follow the real clouds, so a view can stay in full sun for a
minute or more. Within 1.5 km of sagebrush_flats, shadows covered the ground at about
70–130, 200–240, 300–365, 650–710, 940–985, 1050–1095 and 1155–1200 game seconds after
start (one run). The shadows are a few kilometres across with edges a few hundred metres
wide. From the ground, the near ground is either in a shadow or out of it; auto exposure
then evens out the brightness, so a shadow shows mostly as flatter light and fainter tree
shadows (sagebrush_flats at 100 s). Shadow shapes show from higher up, for example
`-ViewFrom=562800,0,40000,-20,150.2` (300 m above sagebrush_flats) at 222 s and 228 s. To
find such times for another view, run the game with `"-ExecCmds=slomo 10"`: game time,
the clouds and the shadows all run 10 times faster.

**Limits.**

- The march ignores the cloud material's storm clouds, third noise, cloud mask and
  layout rotation; the subsystem logs a warning if the rotation or storm amount is not 0.
- Planet curvature is ignored (a flat layer over Z = 0). 20 km from the camera this moves a
  shadow by about 70 m, one texel.
- One texel is 78 m; the shadows are soft and have no sharp cloud edges.
- Between 16 and 20 km from the camera's sun ray, the shadows fade out.
- Game worlds only: the editor viewport shows no cloud shadows.

## Close-up ground relief (WILD-17)

Near the camera the ground has real 3D relief: the rock texture's ridges and the soil's
cracks rise out of the surface with their own silhouettes and shadows. It fades out
between 30 and 50 m from the camera; past 50 m the ground is the plain terrain.

**How it works.**

1. The landscape renders through Nanite (`bEnableNanite`, built from landscape LOD 1, a
   vertex every 5 m). `build_ground.enable_nanite()` turns it on and builds the Nanite
   meshes through `UWildernessBuildLibrary::SetLandscapeNanite`; `build_ground.py` and
   `build_tetons.py` both call it. Nanite displacement works only on Nanite meshes.
2. `M_TetonTerrain` has tessellation on and a second HLSL node, `TetonRelief`
   (`RELIEF_HLSL`), wired to the Displacement input through
   `UWildernessBuildLibrary::ConnectMaterialDisplacement`. The node repeats the ground
   node's layer blend (same weights, stochastic tiling, triplanar rock and height blend)
   on the four layers' texture heights (the ORM alpha), scales each layer by
   `RELIEF_CM` (grass 3, dirt 5, rock 8, snow 2 cm) and multiplies by the 30–50 m fade.
   It samples a mip no finer than `RELIEF_SMOOTH_CM` (rock 3 cm, the soil 1 cm), so the
   rock rises in rounded ridges instead of a fur of texel-sized spikes.
3. Displacement centre 0: the ground only rises, so where the relief is 0 the surface is
   exactly the terrain. A layer without its Fab textures has no relief (a fresh clone is
   flat).
4. Past about 80–100 m of view depth (at 1920 x 1080) Nanite stops tessellating the ground
   (`RELIEF_TESS_END_M`, the material's displacement fade). This measured no GPU
   difference within the noise (about ±1 ms).
5. **One material.** In game worlds `UWildernessNaniteLandscape`
   (`Source/Wilderness/WildernessNaniteLandscape.*`) draws the whole Nanite landscape with
   one material. Each of the 4,096 landscape components has its own material instance (it
   holds that component's heightmap texture), and the Nanite mesh keeps one material slot
   per component. Nanite rasterises and shades one bin per distinct material and
   dispatches every bin every frame, so the landscape cost about 34,000 GPU dispatches a
   frame (see *Traps*). `M_TetonTerrain` reads no paint layers and no heightmap, so at
   BeginPlay (and for each streamed-in level) the subsystem draws every slot with
   `MI_TetonTerrain` itself: one bin. A component instance that sets any parameter
   besides `Heightmap` (paint layers) keeps its own. `build_ground.py` sets
   `bUsedWithNanite` on `M_TetonTerrain` for this.
6. **Shadow pages redrawn after streaming.** `DefaultEngine.ini` sets
   `r.Nanite.VSMInvalidateOnLODDelta=1` (an experimental engine setting): virtual shadow
   maps redraw a cached page once the Nanite clusters it was drawn from reach the detail
   Nanite wanted. Without it the ground shadowed itself in page-sized blocks (see
   *Traps*).

**Off switch.** `r.Nanite.Tessellation 0` (engine console variable, live or in
`-ExecCmds`) turns the relief off; the ground keeps rendering through Nanite. To go back
to the pre-WILD-17 landscape (not Nanite) at run time, use `landscape.RenderNanite 0`.
For A/B runs, `wild.SharedLandscapeMaterial 0` gives each component its own material
again and `r.Nanite.VSMInvalidateOnLODDelta 0` brings the shadow blocks back (both live).

**Cost.** Interleaved CSV runs (3 rounds plus 1 round for the empty cells), 15 s warm-up
and 8 s measured, `csvprofile frames=2000`; median of the frames from 5 s on that took
under 60 ms. Other jobs on this Mac kept the GPU busy in stretches of 100–200 ms frames, and
runs left with too few frames are not listed. Each cell lists the runs of one mode, frame
ms / GPU ms.

| Mode | sagebrush_flats | forest_edge |
|---|---|---|
| As shipped (relief on) | 15.22 / 12.35, 15.20 / 12.36, 15.16 / 12.30 | 14.24 / 12.70, 14.19 / 12.68, 14.31 / 13.75 |
| `r.Nanite.VSMInvalidateOnLODDelta 0` | 15.23 / 12.34, 15.20 / 12.35, 15.14 / 12.30 | 14.41 / 12.87, 14.34 / 12.82, 14.35 / 12.81 |
| `wild.SharedLandscapeMaterial 0` (and LOD delta 0: before the fixes) | 28.60 / 17.32, 28.42 / 17.12 | 27.16 / 17.58, 27.61 / 17.60 |
| `r.Nanite.Tessellation 0` (relief off) | 13.60 / 10.08, 13.61 / 10.08, 13.71 / 10.11 | 12.65 / 10.44, 12.65 / 10.44, 12.75 / 10.52 |
| `landscape.RenderNanite 0` (old landscape) | 14.41 / 11.55, 13.94 / 11.18, 13.90 / 11.15 | 13.07 / 12.76, 13.12 / 12.79 |

- The relief costs about 1.6 ms of frame time and 2.3 ms of GPU time at both views
  (sagebrush_flats 15.20 against 13.61 ms, forest_edge 14.24 against 12.65 ms). Against the
  old landscape the game is about 1.2 ms a frame slower (15.20 against 13.94 ms, 14.24
  against 13.10 ms).
- One material per component (before the fix) cost about 13 ms of frame time and 5 ms of
  GPU time (sagebrush_flats 28.5 against 15.2 ms); see *Traps*.
- The shadow-page redraw after streaming measured no cost (within 0.15 ms).
- `r.Nanite.DicingRate 4` (engine default 2) saved only about 1 ms of GPU time (measured
  before the one-material fix) and is not used.
- `Tools/view_check.sh` with the relief on, before the one-material fix (load 3.6–4.9,
  other GPU jobs running): all
  five views render with their lakes, grass, trees and far forest; average fps
  jenny_lake_shore 7.6, sagebrush_flats 26.0, forest_edge 8.6, alpine_lake 11.8,
  grand_teton_slope 26.3, every view with stretches of 100–200 ms frames from the other
  jobs (1% low 4.8–9.8 fps). The map still has its 223 HLOD actors.

**Traps.**

- **The landscape's scale multiplies the displacement.** Nanite displaces along the
  mesh's own normal in local space, so the landscape's Z scale (432.82) multiplies the
  material's displacement magnitude: 7.5 cm became 32 m and the camera ended up under the
  raised ground. `build_ground.py` divides by the scale (`LANDSCAPE_SCALE_Z`, from
  `teton_terrain.json`). On slopes the relief leans towards vertical (on a 30° slope
  about 11° off vertical, and about 3% shorter; on a 70° cliff about 42° off, and about
  64% of full height).
- **`CameraPositionWS` is the shadow view's origin in shadow passes.** Nanite evaluates
  the displacement once per view it rasterises; a fade from `CameraPositionWS` gave the
  shadow map a different relief from the visible ground (rings of false self-shadow). The
  node measures from `GetPrimaryView().WorldCameraOrigin`.
- **Python cannot connect Displacement.** `MP_DISPLACEMENT` is hidden from Python's
  `MaterialProperty`; `ConnectMaterialDisplacement` does it in C++.
- **Size.** The Nanite meshes added 0.7 GB to `Content/__ExternalActors__/Maps/Tetons`
  (1.79 to 2.51 GB). Landscape LOD 0 (every 2.5 m vertex) made the test map's landscape
  packages about twice as large as LOD 1, so the Tetons would have grown by an estimated
  2.6 GB; the elevation data has 10 m cells, so LOD 1 loses little.
- The game's collision is still the plain terrain: on rock the feet can sink up to 8 cm
  into the relief.
- **A Nanite landscape is one Nanite material per landscape component.** The frame time
  doubled (render thread waiting) while the GPU time rose by only 1–1.5 ms. An Unreal
  Insights trace (`-trace=cpu,gpu,frame,task -statnamedevents`) showed the render thread
  waiting in `InitViews` → `WaitForVisibilityTasks`, whose occlusion task waits for the GPU
  (`GPUBound_WaitingForGPUForOcclusionQueries`), while the render workers spent their time
  in `RHI_Translate` encoding `Nanite::DrawGeometry` and `Nanite::BasePass` dispatches:
  per frame about 7,650 in each of the main and post raster passes, 15,300 in the shadow
  passes and 3,830 in the base pass, against 85, 85, 179 and 58 with the old landscape. The
  game has only two foreground and two background task workers on this Mac. The fix is
  the one material above; `stat` counters and the GPU time do not show this cost.
- **Virtual shadow maps cached the landscape's pages from coarse Nanite clusters.** The
  Nanite landscape shadowed itself in rectangular blocks with stair-stepped (page) edges:
  with the relief on, a large dark patch a few metres in front of the camera
  (`Saved/WILD-17/R_rock_on.png`), bounded on the camera's side by a curved clipmap-level
  edge; with the relief off too (`r.Nanite.Tessellation 0`), dark rectangles beside the
  boulder in the rock view, in place of its real shadow. The old landscape
  (`landscape.RenderNanite 0`) and `r.Shadow.Virtual.Cache 0` showed neither. A page
  cached while Nanite was still streaming the landscape in kept the coarse ground, which
  stands above the fine ground in places and shadows it. `r.Nanite.VSMInvalidateOnLODDelta 1`
  removed the patch and the rectangles with the cache on, also while walking. Rejected:
  the whole cache off (about 4.5 ms of GPU time) and redrawing the landscape's pages every
  frame (`ShadowCacheInvalidationBehavior` `Always`, about 4 ms of GPU time in one run). The relief depends on
  the camera (fade and mip by distance), which the cache cannot track either; no visible
  error came from it in the photos. Photos: `Saved/WILD-17/S_rock_*.png` (not in git).

## Distant terrain (WILD-18)

From the peaks the playable square (20.32 km) used to end in a cliff over a dark blue
void. Now the real land runs on to the horizon around it, and walls on the square's
edges keep the player on the playable map.

**Data.** `SourceData/raw/distant/usgs_3dep_200km_100m.tif` (git-ignored, public domain):
a 2000 x 2000 float32 export of the USGS 3DEP ImageServer in NAD83 degrees. Its sidecar
`.json` records the request, but **the sidecar's bbox is not the raster's extent**: the
server kept the pixels square in degrees and widened the box north and south, so the
raster covers 42.557–45.043 N (about 276 km) by 111.973–109.487 W (200 km), cells about
100 m east-west and 138 m north-south. `prepare_distant.py` reads the GeoTIFF tags and
checks its grids against the playable heightmap (median |difference| 3.9 m, 95th
percentile 36 m as placed; one cell off east gives 11 / 79 m, the sidecar's box 40 /
639 m), and fails if they don't match. It writes three square grids in the map's own
projection (100 m cells to 25.6 km from the centre, 200 m to 51.2 km, 400 m to 99.6 km)
and each cell's lake share (the DEM is hydro-flattened, so a lake is a flat area).

**Mesh (`Tools/distant_mesh.py`).** One mesh, about 545,000 vertices and 1,060,000
triangles (Nanite, 1 cm position steps), a square ring around a hole where the playable
map is:

- the rim, a vertex every 2.5 m (every landscape vertex) on the map's edge at the playable
  heightmap's own height, or at the lake level where the edge crosses a lake: Jackson Lake
  (2055.4 m) across the north-east corner and Lake7 (3051.9 m, a tarn) on the south edge;
- under the landscape, a curtain 0.5 m inside the edge and an apron 20 m inside, each
  vertex the rim vertex moved straight in (clamped at the corners), 3 m under the lowest
  landscape within 30 m. A brute-force test checks every triangle against the heightmap:
  on dry land the strip stays under the landscape, in a lake under the water level at the
  edge, and past the curtain at least 3 m under the ground. A crack between the landscape
  and the rim would show ground, not sky;
- rings of 100, 200 and 400 m quads out to 99.6 km, zipped to each other by triangle
  strips;
- a skirt: three coarse loops out to 300 km at the outer ring's smoothed heights, so
  everything below the horizon is ground;
- every vertex dropped by d² / 2R (d its distance from the playable square, R 6360 km):
  0 at the edge, 629 m at 99.6 km straight out from a side and 1258 m at the ring's
  corners. The material adds the drop back for its elevation rules (`EdgeHalfM`,
  `EarthRadiusM`);
- near the edge, the playable heights minus the 100 m data (mean 5.4 m, up to about 60 m on
  cliffs): smoothed over 150 m along the edge and faded out over 1 km, plus what the
  smoothing leaves, in full on the first ring's inner loop (40 m out) and faded out over
  the next 200 m. So the first ring meets the rim the way the 100 m data slopes there
  (within 0.1 m; before, steps of up to 55 m).

**Colour.** The terrain material's layer rules
(snow above a noisy snowline, rock on steep and alpine ground, grass and soil by the class
map) depend on 10 m slopes and 8–40 m noise, so they cannot run on a 100 m mesh (the
smooth slopes turned every distant mountain white in the first try). `distant_mesh.py`
evaluates them in numpy on the playable map's 10 m class cells instead, then:

- at the rim each vertex takes its own edge cell's grass, dirt, rock and snow weights and
  forest share;
- further out (WILD-24) they follow the real land cover: `Tools/prepare_landcover.py`
  classifies LANDFIRE 2025 EVT at 90 m into the playable map's nine classes with
  `prepare_vegetation.py`'s own rules (developed land and quarries take the land around
  them) → `teton_distant_landcover.png` (100 m samples out to 99.6 km). Per class, a table
  fitted on the playable map's cells of that class gives the mean weights by elevation and
  by slope at the ring's cell size; each vertex mixes the tables by its share of each class
  (tent-filtered over about two cells). So a forest is forest at any height, a sagebrush flat
  is sage and soil, and snow lies where the land cover has snow or above the playable map's
  own snowline (3050 m, up to 225 m lower in places). The rim's own values blend in over
  `COVER_FADE_M` (200 m). The 90 m classes agree with the playable map's 10 m classes at
  82% of its cells;
- the editor puts the weights in UV channels 1–3 (and the plant cover in 0) (vertex colours are stored as sRGB
  bytes and would come back wrong), and the material mixes the terrain material's plain
  colours by them, with a dark canopy over about the forest share of the ground (past the
  band of real trees beyond the edge, see below) and dark water over lakes;
- within 1 km of the camera a second node draws the terrain material's own textured
  ground (`build_ground.GROUND_HLSL`, with the mesh's weights instead of the class map)
  and fades it into the plain colours by 3 km (`NEAR_BAND_M`); past 3 km it samples no
  texture. So standing at the wall, the ground beyond it is grass and soil texture, not a
  flat tan plain. `MI_DistantTerrain` gets the same Fab texture sets as `MI_TetonTerrain`
  (from `Tools/nature_assets.json`), so like it, it stays out of git; without them the
  band is plain colour.

Checked at equal distance from the summit (looking east, 73 points along the east edge,
100 m and 300 m either side of it): the final image differs by at most 1 of 255 per
channel across the seam, the base colour by at most 8. The far land looks pale from the
peaks because of the lighting and the atmosphere, not the distant material: with fog and
aerial perspective off (`ShowFlag.Fog 0`) the same ground is tan and olive; with them on,
the playable valley 10–20 km out was as pale before WILD-18 (mean 169, 173, 178 of 255
with the old fog and no distant terrain, 162, 167, 171 now). Turning the height fog off
or halving its opacity cap barely changes it (the sky atmosphere's aerial perspective does
most of it); `AerialPespectiveViewDistanceScale` 0.3 only made it less blue.

**Fog.** The height fog painted the sky below the horizontal as one dark blue band
(downward rays never leave the fog). `build_distant.py` now applies the fog out to 450 km
only (past the skirt's corners) and caps it at 80% opacity, so the sky keeps its own
haze and the far land shows a little through the fog. The sagebrush_flats view changes
by a mean of 1.2 of 255 per channel. With the old fog settings set back at run time
(`FogCutoffDistance 0`, `FogMaxOpacity 1`), the mean signed change per channel is within
0.04 of 255 at jenny_lake_shore, alpine_lake and grand_teton_slope (about 1% of pixels
change by more than 10, all on moving water and clouds), and 1.4, 0.5, −0.8 on the
summit looking west, all of it the band between the horizon and the eye level.

**Cracks between the landscape's proxies (fixed).** From the peaks, dotted straight lines
showed on the valley floor in a 1270 m grid: the borders of the landscape's streaming
proxies, whose Nanite meshes are simplified one by one and part by hairline cracks far
away (42% of the sky-coloured specks in the base-colour view lay within 15 m of a 1270 m
line; none more on the 317.5 m component borders). Before WILD-18 the sky behind them was
under the height fog, the same colour as the hazy ground; with the fog cut off it shows.
The landscape's Nanite meshes now have skirts (`NANITE_SKIRT_DEPTH` in `build_ground.py`,
`ALandscape::EnableNaniteSkirts`), and the lines are gone (523 such specks to 142, none
on the grid).

**Walls.** `MapEdge_North/East/South/West`: blocking volumes 100 m thick whose inner faces
are the square's edges, from 100 m below the lowest ground to 1 km above the highest.
The distant mesh has no collision. The map teleport (WILD-19, `feature/WILD-F4-map-teleport`)
clamps its target 1 m inside the square and finds the ground with a capsule sweep
(radius 40 cm), so it never lands in or beyond a wall.
Checked with a scripted walk: `-ViewFrom=1012000,0,9500,0,0 -ViewDrop -ViewWalk=20` (40 m
inside the east edge, walking east for 60 m) stops at X = 1015959.9 cm, the edge less the
capsule's 40 cm radius. `AWildernessCharacter::GroundBelow` (spawn settling, `-ViewDrop`)
looks through blocking volumes, so it never takes a wall's top for ground.

**Cost.** Interleaved runs (3 rounds, the order of on and off swapped each round), the
same map with `wild.DistantTerrain 1` or `0`, `csvprofile frames=1200` from the start,
median of the frames from 10 s on that took under 60 ms. GitHub Actions jobs kept the
1-minute load at 7–18. Each cell lists the runs' median GPU ms, then the median of the
three.

| View | Distant terrain on | Off | On − off, per round (median) |
|---|---|---|---|
| sagebrush_flats | 15.91, 14.64, 14.78 (14.78) | 15.30, 14.86, 14.29 (14.86) | +0.61, −0.22, +0.48 (+0.48) |
| forest_edge | 15.54, 16.54, 15.79 (15.79) | 15.17, 16.64, 16.13 (16.13) | +0.36, −0.09, −0.34 (−0.09) |
| summit, looking west | 13.15, 13.52, 12.92 (13.15) | 12.78, 14.02, 13.14 (13.14) | +0.37, −0.50, −0.22 (−0.22) |

The difference is within the noise of these runs (about ±0.6 ms between rounds), so the
distant terrain, with its shadows, costs well under the 1 ms budget. It casts shadows
(`CAST_SHADOWS` in `build_distant.py`); turning them off was not needed.

After the fix round (rim every 2.5 m, curtain, textured band, landscape skirts), the same
method with GitHub Actions jobs keeping the load at 6–13:

| View | Distant terrain on | Off | On − off, per round (median) |
|---|---|---|---|
| sagebrush_flats | 13.41, 13.42, 13.41 (13.41) | 13.44, 14.12, 13.44 (13.44) | −0.03, −0.70, −0.03 (−0.03) |
| summit, looking west | 13.12, 11.89, 11.91 (11.91) | 11.72, 11.61, 11.48 (11.61) | +1.40, +0.28, +0.43 (+0.43) |

The textured band first ran its noise on every distant pixel and cost the summit view
+0.67, +1.31 and +1.47 ms; it now returns the plain colours before any of it past
`NEAR_BAND_M`. At the east wall (the band filling half the screen) on − off was −2.32,
−0.65 and +0.07 ms (measured before that early return). The skirts and the textured band are in both columns (the band only
shows with the distant terrain on).

**Land cover from afar (WILD-24 fix round).**

- Past the grass and sagebrush's draw distance (35–50 m and 70–100 m) the ground takes on
  their colour (`build_ground.VEG`, `veg_hlsl`): grass a darker green, sagebrush a lighter
  grey-green, weighted by the cover map. Both the terrain material and the distant
  material use it. The distant mesh carries the grass and sage cover in UV channel 0
  (`distant_mesh.CHANNELS`, 8 bytes a vertex). Nanite keeps only UV channels 0–3: a
  fifth channel reads as 0.
- Where plants cover half the ground or more, its specular drops to 0, and under trees the
  distant material's drops to `GroundSpecular` (0.1). At the low angles the ground is seen
  at past 100 m, Unreal keeps a grazing reflection for any specular over about 0.05. The
  distant mesh is out of Lumen's scene, so it reflects the bright sky. That sheen, more
  than the bare soil's colour, made the pale band past the plants, and made the forest
  floor past the wall pale grey-lavender. Evidence: `ShowFlag.Specular 0` turned both
  olive and brown, while the base colour was already the same across the seam.
- The canopy covers forest-class ground (forest share 0.7–0.95) in full, aspen by half,
  and sagebrush and meadow (under 0.25) only in scattered stands. Rocky forest slopes keep
  it; only snow hides it.
- Haze: height fog density 0.0015 → 0.0003 (`build_distant.FOG_DENSITY`, set by
  `set_fog` and `build_tetons.build_sky`). Aerial perspective distance scale 1.0 → 0.25
  (`AERIAL_PERSPECTIVE_SCALE`); at 1.0 the aerial perspective did most of the haze.
  Halving the sky atmosphere's Rayleigh and Mie scattering for the map's 2000 m datum
  barely changed the summit view, so they stay at their defaults.

**Past the edge (WILD-24).** The plants carry on past the wall:

- `teton_distant_landcover_band.png`: 10 m classes over the map and 2.54 km around it.
  Inside it is `teton_vegetation.png` cell for cell; outside, the 90 m classes with their
  stair-steps rounded, and within 80 m of the edge the edge cells carried outward and
  thinning out in noisy patches, so stands run on across the edge (99.8% of the first
  cells past the edge match the edge cell beside them).
- Trees and rocks: `nature_placement.py` runs the same rules over that band with its own
  seed and keeps what lies past the edge → `Saved/Nature/placement_band.bin`, with each
  record's ground height on the distant mesh (`distant_mesh.Surface`: the mesh's own
  triangles). Trees fill the band and thin out over its last 800 m, where the distant
  material's canopy colour fades in (`TreeBandM`, `TreeFadeM`); rocks and young aspen only
  within their draw distance of the edge, saplings within 35 m; nothing on the land cover's
  water or a lake of the distant height data. `build_nature.py` puts them in
  `NatureEdge_<row>_<col>` cells on the same 1270 m grid (136 cells: about 583,000 pines
  and spruces, 37,000 aspens, 14,600 rocks), standing at their recorded height, with no
  colliders and only the groups that can be seen from inside (near meshes within 55 m of
  the edge, billboard bands and cards within their end distance). They stream and get HLODs
  like the rest. Past the edge the slopes come from the 100 m mesh, which has 2–4 times
  fewer cells over 45° than the 10 m map, so rock density dropped at the edge (scree from
  1804 to 1045 per km² on the west edge). For the first 150 m the band takes the edge
  column's slopes and cliff zones, blending into the mesh's over the next 100 m
  (`SLOPE_CARRY_M`, `SLOPE_FADE_M`): scree is now 1551 per km² there (north 1633 inside, 1521
  outside; south 847, 500). Band elevations include the Earth-curvature drop, as the edge
  cover does.
- Grass, wildflowers and sagebrush: the landscape grass types grow only on the landscape,
  and a static copy of them over the band would be millions of instances. Instead
  `UWildernessEdgeCover` (a game-world subsystem) grows the same varieties (mesh, density,
  scale, cull distances, shadows) at run time on the distant mesh, from `DA_EdgeCover`
  (`distant_mesh.py` → `Saved/Distant/edge_cover.bin` → `BuildEdgeCoverData`): four strips
  of samples every 2.5 m out to 100 m past the edge (the sagebrush's end cull distance), with
  the mesh's height and the terrain material's grass output (`COVER_HLSL`'s rules on the
  band's classes). It makes 50 m tiles when the camera comes within 100 m of them (at most
  two a frame) and drops them past 120 m; anywhere else it does nothing. Placement is a
  jittered grid fixed in the world, so a tile made again grows the same plants.
  `wild.EdgeCover 0` turns it off for A/B runs. Like the landscape grass it follows
  `grass.DensityScale` (for grass types with density scaling on) and
  `grass.CullDistanceScale`, and remakes its tiles when either changes. Its root component
  is Static, like the grass components on it.

GPU time of WILD-24 (fix round included) against the map before it (80caede), median ms
over 1200 frames, interleaved, three rounds:

| View | Before | After | After − before, per round (median) |
|---|---|---|---|
| sagebrush_flats | 12.95, 12.75, 12.69 | 13.14, 13.04, 12.89 | +0.19, +0.29, +0.20 (+0.20) |
| summit, looking west | 11.63, 11.59, 11.51 | 11.75, 11.34, 11.36 | +0.12, −0.25, −0.15 (−0.15) |
| 250 m inside the east edge | 12.49, 12.16, 12.28 | 12.60, 12.55, 12.46 | +0.11, +0.39, +0.18 (+0.18) |

**Known limits.**

- Past the edge the classes come from 90 m cells: stands are rounder and coarser than the
  playable map's 10 m ones.
- Small dark cloud specks sit on the far horizon from the peaks: distant cloud bases
  under the height fog, against the sky the fog no longer covers.
- Above about 3,100 m the distant mountains are mostly snow, as the terrain material makes
  the playable peaks: the per-class tables carry the playable map's snowline, and LANDFIRE
  marks snow and ice on only 0.15% of the ring, so this is the game's snowline, not the
  real snow cover of the Wind Rivers or the Absarokas.
- North-south the data reaches 138 km from the centre but the mesh uses only 99.6 km
  (a square); the skirt carries on from there.

**Iterating.** `Tools/build_distant.sh` rebuilds the mesh, material, actor, walls and fog
settings in the saved map in about 1 min; `build_tetons.py` calls the same `build()`.
`M_DistantTerrain`, `MI_DistantTerrain`, `SM_DistantTerrain` and `DA_EdgeCover` are build products like the other
generated `Content/Terrain` assets, committed with the map (WILD-8). The trees past the edge stand on the
mesh: after `build_distant.sh` changes it, run `build_nature.sh` and `build_hlods.sh` too. `wild.DistantTerrain 0` (console,
not in shipping builds) hides the distant terrain for A/B runs.

## In-game map (WILD-19)

**Using it.** **M** (or the gamepad's View / Back button, `Gamepad_Special_Left`) opens a
full-screen map of the 20.32 km square and pauses the game. It shows the shaded relief, the
lakes, the landmarks of `teton_terrain.json` and an orange arrow at the player pointing the way
they face (yaw 0 is east, right on the map). Move the cursor with the mouse or the gamepad's
left stick (see *Cursor* below); a left click, Enter or the gamepad's A button (bottom face)
takes you there, facing as before. M, Escape, View or B (right face) close the map. While the map is open it has the
input focus (`FInputModeUIOnly`), so the game's own A (jump) and stick bindings do nothing; if
something else takes the focus (switching apps, for example), the map takes it back on its next
tick, so M / Escape / View / B still work.

**Cursor.** It starts on the player. The left stick moves it at a speed per real second
(`SWildernessMap::StickCursorSpeed`), so the frame rate does not change how far it goes: nothing
inside the 0.2 dead zone, then rising with the square of the tilt past it, up to 0.4 picture
widths (8.1 km) a second at full tilt. It stops when the stick reads 0 again. The mouse moves it
only when the pointer really moves (a cursor delta that is not zero): Slate also sends mouse moves
while the pointer rests over the window, every frame or two. Until WILD-20 the map followed those
too, so with the pointer resting on the picture the stick could not move the cursor (see *Traps*).

**Keys after the map closes** (`FWildernessMapInputGuard`, a Slate input pre-processor
registered while the map is open and until it is no longer needed). The key or button that closed
the map, and any other key pressed on the map and still held, are ignored until released: OS key
repeats of a held M or View would otherwise reopen the map, a held gamepad A would jump, a held
Enter would take a photo. The key that closed the map is also ignored if pressed again within
0.3 s (`RepressSeconds`), so the second click of a double-click on the map does not take a photo.
The confirm still happens on the press (mouse down, key down), not the release. Ignored presses
are logged as `Wilderness map: ignored <key> ...`. Closing also happens when the character ends
play or is unpossessed (`EndPlay`, `UnPossessed`), which unpauses the game and gives the input
back to it.

**Where you land** (`AWildernessCharacter::TravelTo`, `FindLanding`, `EvaluateLanding`; also used
at spawn and after a fall out of the world, through `SettleOnGround`):

1. The point is clamped to 1 m inside the landscape. The player's capsule is swept down the whole
   column on the Pawn channel (what blocks the player: the terrain and the trunk and rock
   colliders; not the Water-plugin lakes' collision, which a WorldStatic query hits at the water
   surface). The sweep ignores the nature cells (actors with `UWildernessNatureCollision`): a trunk
   collider is 4 m tall, and stopping on it put the player in the canopy. A sweep rather than a
   line trace, so on a slope the capsule's lower hemisphere stops where it touches the ground
   instead of starting inside it.
2. The spot is good if the surface the capsule touches is walkable for the movement component
   (`IsWalkable`, 50° here) and the capsule there overlaps nothing that blocks it (a trunk, a
   rock). Then the player stands 5 cm above the contact (`LandingClearance`), walking.
3. Inside a lake outline (`AWildernessLake`) the movement component's own rule decides: standing
   there, is `SwimImmersion` (55%) of the capsule under water? If so the player swims, floating
   where buoyancy holds them (eyes 20 cm above the water), but never lower than standing on the
   bed: in water from about 1.0 to 1.5 m deep they rest on the bed, swimming. Shallower, they
   stand on the bed, wading. A swimming spot does not need walkable ground.
4. If the spot is not good, rings around it are searched, nearest first (every 1 m out to 20 m,
   then every 2.5 m out to 100 m, `LandingSearchRadius`), and the gentlest good spot on the first
   ring that has one is taken. If there is none within 100 m, the player is put down at the
   chosen point anyway, at the swept height (so not inside the ground), falling if it is not
   walkable. The log line says which: `landing at the chosen point`, `moved N m ... (there: slope
   65 deg, not walkable)` or `blocked by Nature_11_09`, or `fallback: ...`. On the Grand Teton
   the search checked up to 1445 spots in 3 ms.
5. If the nature cells within 50 m of the landing (tree and rock colliders) have not streamed in
   yet, the player stays there without gravity until they have, with the spawn's own wait and its
   30 s timeout, then `SettleOnGround` looks for the landing again (now with the colliders) and
   sets them down. In the test runs this took 0.5–0.6 s (WILD-19) and 0.02–0.84 s over ten 13–17 km
   teleports (WILD-20). The screen is black meanwhile (see *Teleport fade*).
6. If the sweep finds nothing (ground not loaded), the player waits without gravity 1 m above the
   highest ground of that 160 m map cell (`DA_TetonMap`'s height grid, the highest heightmap
   sample in each 64 × 64 quad block), never inside the terrain; the streaming wait asks about the
   cells around that highest ground, not around the hold point above it; and `SettleOnGround` sets
   them down once the sweep finds ground. On the Tetons map the terrain is always loaded (see
   *Streaming and HLODs*), so this only happens with `-TeleportTraceMiss`.

**The picture.** `Tools/make_map_image.py` makes it from the project's own public-domain data
only (`teton_height.r16` and the lake outlines in `teton_terrain.json`): an elevation tint times
a hillshade (sun from the north-west, relief exaggerated 1.5 times), lakes filled from their
outlines, 2048 × 2048, row 0 north. `teton_map.json` beside it holds the picture's world corner
and size, the labels and the height grid. `Tools/import_map.py` imports the picture as
`T_TetonMap` (UI texture group, mipmaps) and writes `DA_TetonMap`
(`UWildernessMapData`, `Source/Wilderness/WildernessMapData.h`), which the game loads by path.
Both are in `/Game/Terrain`, which packaged builds always cook. To change the look, edit the
constants at the top of `make_map_image.py` and run `Tools/import_map.sh`. The repo is public,
so `import_map.py` imports the picture with the classic `TextureFactory`: an Interchange import
(the editor's default) stores the absolute source path, `/Users/<name>/...`, in the asset's
import data. The script replaces a `T_TetonMap` with Interchange import data, and fails if either
saved `.uasset` contains the project's absolute path or a `users/` folder, if the editor did not
actually import the picture (it can leave the old texture in place), or if the import data's MD5
is not the PNG's. Check by hand with `strings Content/Terrain/T_TetonMap.uasset | grep -i users`
(no output).

**Code.** `SWildernessMap` (Slate, `Source/Wilderness/SWildernessMap.*`) draws the map and
handles its keys, mouse and stick; `FWildernessMapInputGuard` (same files) keeps the closing key
from reaching the game; `AWildernessCharacter` opens and closes it (`OpenMap`, `CloseMap`),
pauses the game and teleports (`TeleportFromMap`, `TravelTo`, `FindLanding`). The character holds
`DA_TetonMap` in a `UPROPERTY`; the widget keeps only a weak pointer to it. The character ticks
while paused (`bTickEvenWhenPaused`), but only for the `-AutoPhoto` / `-MeasureFps` timing, the
shutter and unregistering the input guard.

**Tests.** Logs and photos of the runs below are in `Saved/WILD-19/` (git-ignored).

- Map photo: `... /Game/Maps/Tetons -game -RenderOffscreen -ResX=1920 -ResY=1080 -MapOpen=12
  -AutoPhoto -AutoPhotoDelay=16 "-ExecCmds=r.SetRes 1920x1080w"`. The photo is the map, and its
  log line's game time is still the opening time 4 s later (paused). At the quit the log shows
  `Wilderness map: closed (end play: EEndPlayReason::Quit)`.
- Teleport: `... -MapTeleport=X,Y -AutoPhoto -AutoPhotoDelay=16` (off-screen as above). Points
  used for WILD-19, with the result 3 s after landing (every capsule clear of the ground, trees
  and rocks):

  | Point | X, Y (cm) | Landing | Result |
  |---|---|---|---|
  | Flat, 1.3 km from the start | 200000, 450000 | at the point, slope 2° | standing, 0.00 m off |
  | 36° slope, 2.4 km | -150000, 450000 | at the point, slope 36°; held 0.5 s for the cells | standing, 0.00 m off |
  | Flat, 7.2 km east | 800000, 400000 | at the point; held 0.5 s for the cells | standing, 0.00 m off |
  | Jenny Lake, 36 m deep | 0, 420000 | at the point | swimming at the surface, eyes 20 cm above it |
  | 32° slope, 4.3 km, `-TeleportTraceMiss` | -300000, 700000 | held at the cell's highest ground + 1.9 m, set down after 0.3 s | standing, 0.00 m off |
  | Jenny Lake shore shelf, 1.08 m deep | 61500, 493000 | at the point: swimming, resting on the bed, capsule bottom 5 cm above it (the old placement put it 34 cm into the bed) | swimming, drifted 1.02 m down the 7° bed, bottom 2 cm above it, eyes 26 cm above the water |
  | Lodgepole pine trunk (from `placement.bin`) | 136846, 445088 | blocked by the trunk, moved 1.0 m | standing beside the tree, 1.00 m off |
  | Grand Teton face, 65°, 770 m from the summit | -562750, 580750 | not walkable; moved 27.5 m to a 35° spot (1445 spots checked, 3 ms) | standing on 35°, 27.50 m off |
  | Grand Teton face, 69°, 13 m from the summit | -579750, 655750 | not walkable; moved 12.0 m to a 50° spot (497 checked, 1 ms) | standing on 50°, 12.00 m off |
  | Grand Teton, 45° | -577250, 655750 | at the point, slope 45° | standing on 45°, 0.00 m off |

  `-MapTeleport=12x,450000` logs `-MapTeleport=12x,450000: 12x,450000 is not two numbers X,Y (world
  cm); no teleport` (and `-MapTeleport=1,2;3` names `3`).
- Input, simulated: `-MapTeleport=X,Y -MapInputTest=mouse` (M open; M held with repeats closes
  the map and it stays closed; M open; all focus cleared, the map takes it back; Escape close; M
  open; a double-click on the point teleports there and its second click is ignored, no photo) or
  `=gamepad` (the same with View, View held, View, B; then the left stick: at tilt 0.6 for 1 s it
  must move the cursor its speed times the real time taken, within 15%; it steers the cursor to
  within 1.5 m of the point while the test sends Slate's mouse moves for a pointer resting on the
  map where it opened; released, the cursor must not move; pushed and then the focus cleared before its release, the cursor must not move either; A held with repeats: no jump). `=fade` and `=cancel` are described under *Teleport fade*.
  `WildernessRunMapInputTest` (`Source/Wilderness/WildernessMapInputTest.*`)
  sends the events into `FSlateApplication::Process*Event`, the same entry point as the
  platform's real input, so they go through the input guard, the viewport, the Enhanced Input
  mapping and the map widget. Both passed (10/10, and 14/14 for the gamepad since the WILD-20 review fixes). The steering asks for
  the tilt whose speed (`StickCursorSpeed`) would cover the distance left in 0.25 s, so it closes
  in without overshooting at any frame rate (the WILD-19 version's lowest tilt, 0.45, moved the
  cursor 13 m a frame at 60 fps against the 1.5 m tolerance). During the stick steps the map
  ignores mouse moves with a non-zero delta (`SetIgnorePointerMotion`, not in shipping builds), so
  someone using the Mac's mouse cannot move the cursor; an input pre-processor did not do it (in
  off-screen runs it saw none of the pointer's moves that reached the map). Not tested: a real
  mouse, keyboard and gamepad by hand, a real app switch (the test clears the focus instead), and
  the gamepad's own analog dead zones and button mapping on macOS.
- `-MapOpen=8 -MeasureFps=3 -AutoPhoto -AutoPhotoDelay=10` measures 3 s of the open map's
  frames (before this fix the measurement's world timer never fired while paused).

**Teleport fade (WILD-20).** A teleport from the map happens behind a fade to black
(`AWildernessCharacter::StartTeleportFade`, `TickTeleportFade`; the camera manager's manual fade,
`SetManualCameraFade`, set from the character's Tick):

1. **Out.** On the confirm the map closes and the screen fades to black over 0.3 s
   (`TeleportFadeOutSeconds`) at the old place. The player is not moved yet.
2. **Black.** When it is black, `TravelTo` moves the player and the hold of steps 5 and 6 above
   runs. The screen stays black until the player is set down, and then until the nature cells
   within 300 m (`TeleportFadeStreamingRadius`) are activated too, at most 2 s more
   (`TeleportFadeExtraWait`), so the trees just past the hold's 50 m do not pop in. That query asks
   every 0.1 s (`StreamingCheckInterval`, as the hold does) and only about the nature cells' grid
   (`NatureGridName`, `MainPartition`; `TargetGrids`), so a future grid whose loading range is
   shorter than 300 m cannot hold the screen black for the whole 2 s every time (today the only
   other grid, the HLODs', loads within 32 km). At the first fade
   the character checks that the grid exists and logs `... asks about grid MainPartition only: 245
   of the 307 streaming cells (by grid: MainPartition 245, HLOD0 62)`; if no cell is in that grid
   it warns and asks about every grid. If the hold timed out, the fade comes in at once (`the hold
   timed out`); `TravelTo` resets that flag, so only this travel's own hold counts.
3. **In.** It fades back in over 0.5 s (`TeleportFadeInSeconds`), so even a teleport that needs no
   wait (a lake far from any tree) takes 0.8 s and looks deliberate.

Details:

- **Even fade.** The engine blends the overlay towards black in linear light: an amount A leaves
  (1 − A)^(1/2.2) of the brightness on screen (a photo at A = 0.43 kept 78%), so a linear ramp
  stayed bright and went dark only at the end. The character passes 1 − (1 − t)^2.2, so the
  brightness on screen falls evenly (a photo at t = 0.36 kept 63%).
- **Clock.** Real frame time (slomo does not stretch it). The visible ramp advances at most 0.1 s
  per frame (`TeleportFadeMaxStep`), so a hitch cannot skip it; the 40 s black limit and the 2 s
  extra wait count the real time unclamped, so a low frame rate does not stretch them (at
  `t.MaxFPS 5` the limit fired 40.0 s after the travel by the wall clock; counted in clamped steps
  it would have taken 80 s). While the map pauses the game the fade stops and keeps its amount,
  and the black time does not count; it goes on when the map closes.
- **Input** does nothing from the confirm until the fade-in ends: move, look, jump, sprint, photo
  mode, shutter, zoom, aperture and autofocus. The handlers return early while the fade runs
  (`IgnoreInputWhileFading`), so whatever ends the fade (the fade-in finishing, the 40 s limit,
  a cancel, `ClearTeleportFade` at end play or unpossession) gives the input back; there is no
  ignore-input counter to balance. Releases still go through (`StopSprint`, `StopJumping`). A key
  pressed during the fade and still held afterwards (Shift) does not act until pressed again; a
  held movement key moves the player as soon as the fade ends. The map key still works, for a
  second teleport or a cancel. Presses ignored are logged (`teleport fade: ignored jump (black)`)
  and the `done` line counts them.
- **Closing the map during the fade-out cancels the teleport.** Reopen the map while the screen is
  fading out (it stops there) and close it without choosing a point (M, Escape, View, B): the
  player does not travel and the screen fades back in from where it was (`teleport fade: cancelled
  at 0.34 black (the map closed without a choice: Escape) ...`, `done (cancelled)`). Choosing a
  point redirects instead. Once the screen is black the player has already travelled, so closing
  the map then (or during the fade-in) lets the fade go on.
- **A second teleport** during the fade-out redirects it (only the new point is visited); while
  black, it travels at once and restarts the hold; during the fade-in, it fades out again from
  where it is.
- **Never stuck black.** The hold ends by its own timeout (30 s, `-SpawnWaitTimeout`), and the
  fade then comes back in. If the player is still held after 40 s black (`TeleportFadeMaxBlack`),
  it fades in anyway with a warning. The hold's timeout counts game seconds, which run slower than
  real ones with slomo or with frames longer than the world's frame-time limit, so the 40 s limit
  can come first even with the default timeout. End play and unpossession clear the fade at once
  (`ClearTeleportFade`). If the controller's camera manager changes during a fade, the fade is
  taken off the old one first. Only map teleports fade; the spawn and a fall out of the world do not.
- **Log lines** (`LogTemp`): `Wilderness: teleport fade: confirmed ...` (with the fade's state when
  a second teleport comes), `... fading in (<why>) after N s black; at <where>, movement M, ground
  under the player (...); nature cells within 50 m loaded, within 300 m ..., within 1500 m ...`
  and `... done ...; out N s, black N s (held for streaming N s, then N s more), in N s; N s from
  the confirm (real seconds); input ignored: N move / look frames, N presses`. `Wilderness: teleport result ...` now waits until the fade is over.

**Tests** (logs and photos in `Saved/WILD-20/`, git-ignored). Ten teleports in one run, alternating
between opposite sides of the map (13–17 km each; two forests, two Jackson Lake points, high
meadow, sagebrush flats):

    ... /Game/Maps/Tetons -game -RenderOffscreen -ResX=1920 -ResY=1080 "-MapTeleport=681800,-615700;-390400,733800;550000,-400000;-750000,0;750000,0;-595100,-575900;550000,550000;2500,-761700;0,750000;450500,-762000" -TeleportPhotos -AutoPhoto -AutoPhotoDelay=900 "-ExecCmds=r.SetRes 1920x1080w,r.VSync 0"

| # | Point (X, Y cm) | What | Result | Held s | Black s (after set down) | Confirm to clear s |
|---|---|---|---|---|---|---|
| 1 | 681800, -615700 | lodgepole forest, NE | standing 8°, 0.00 m off | 0.30 | 0.30 (+0.00) | 2.32 (mid-fade photos) |
| 2 | -390400, 733800 | spruce-fir, 2795 m, SW | standing 12°, 0.00 m | 0.84 | 1.60 (+0.76) | 2.41 |
| 3 | 550000, -400000 | Jackson Lake, 36 m deep | swimming, eyes 20 cm above, 0.00 m | 0.02 | 0.02 (+0.00) | 0.90 |
| 4 | -750000, 0 | alpine meadow, W | standing 7°, 0.00 m | 0.59 | 0.64 (+0.05) | 1.47 |
| 5 | 750000, 0 | sagebrush, E | standing 1°, 0.00 m | 0.52 | 0.95 (+0.43) | 1.77 |
| 6 | -595100, -575900 | lodgepole forest, NW | standing 14°, 0.00 m | 0.55 | 0.55 (+0.00) | 1.36 |
| 7 | 550000, 550000 | sagebrush, SE | standing 0°, 0.00 m | 0.28 | 0.28 (+0.00) | 1.10 |
| 8 | 2500, -761700 | sagebrush, N | standing 15°, 0.00 m | 0.43 | 0.43 (+0.00) | 1.25 |
| 9 | 0, 750000 | sagebrush, S | standing 1°, 0.00 m | 0.57 | 0.71 (+0.14) | 1.53 |
| 10 | 450500, -762000 | Jackson Lake, 5.5 m deep | swimming, eyes 20 cm above, 0.00 m | 0.02 | 0.02 (+0.00) | 0.84 |

After the review fixes (input ignored during the fade, real-time limits, the 300 m query throttled
and on the nature grid only) the same run (`r2_chain.log`, photos `r2_chain_*.png`) gave the same
landings (same slopes, 0.00 m off, both lake points swimming with the eyes 20 cm above the water,
every capsule clear) and held 0.02–1.37 s, black 0.02–1.69 s (0–0.72 s of it after the set-down,
3 of 10 waited), 0.90–2.60 s from confirm to clear (3.01 s for the first, with its two mid-fade
photos).

Every capsule was clear and every fade came back in with ground under the player and the cells
within 50 m and 300 m activated; the cells within 1.5 km were all activated only at the second lake
point. Out took 0.30–0.32 s and in 0.49–0.57 s, except the first teleport (1.39 s out, 0.62 s in),
whose two mid-fade photos stalled frames. At both lake points the streaming queries reported the
cells within 300 m activated after 0.02 s; probably no nature cell reaches those parts of the lake
(not checked).

**How long to stay black.** The same ten points with the extra wait off
(`-TeleportFadeRadius=5000`) and at the whole loading range (`-TeleportFadeRadius=150000`), one run
each, no photos:

| Fade waits for | Extra black after set down | Confirm to clear, mean |
|---|---|---|
| 50 m (no extra wait) | 0 | 1.31 s |
| 300 m (shipped) | 0–0.76 s, mean 0.14 s; 4 of 10 waited | 1.50 s (with photos) |
| 1.5 km (the whole loading range) | 0–0.83 s, mean 0.42 s; 9 of 10 waited, none hit the 2 s limit | 1.65 s |

300 m covers the trees that draw as full meshes (to 55 m) and the billboard band (to 120 m) with
room to spare. Past that a cell not yet loaded shows its HLOD, whose merged billboards look much
like the cell's own, so waiting for the whole range would add about 0.3 s per teleport for little
change. Other jobs loaded this Mac during all runs, so the times are rough.

Other paths:

- **30 s timeout:** `-MapTeleport=800000,400000 -TeleportNotLoaded -TeleportPhotos -AutoPhoto
  -AutoPhotoDelay=50`. The hold warned `... were not all activated after 30.1 s`, the player was
  set down at the point, and the fade came in `(the hold timed out) after 30.09 s black`; standing,
  0.00 m off, capsule clear.
- **Black limit:** the same with `-SpawnWaitTimeout=60`: `still held after 40 s black; fading in
  anyway`, fade-in with `the player is still held`. With the fade over, `-TeleportNotLoaded` no
  longer applies, so the hold ended 0.6 s later and set the player down (standing, 0.00 m off).
- **Second teleport while held:** `-MapTeleport=800000,400000;-750000,0 -MapTeleportGap=1.5
  -TeleportNotLoaded -SpawnWaitTimeout=5`: the map opened over the black screen (game paused), the
  confirm found the fade `black at 1.00` and travelled at once; one fade-in after the second
  hold's 5 s timeout, one result, at the second point. With `-MapTeleportGap=0.5` and no forcing
  the second confirm came 0.24 s into the first hold: the same, 1.60 s from that confirm to clear.
- **Second teleport during the fade-out** (`-MapTeleportGap=0.15`): `fading out at 0.51 black;
  redirecting the fade-out`; only the second point was visited. **During the fade-in**
  (`-MapTeleportGap=2.5 -TeleportNotLoaded -SpawnWaitTimeout=2`): `fading in at 0.63 black;
  fading out`, back to black in 0.13 s, then the second teleport as usual.
- **End play while black** (`-TeleportNotLoaded -AutoPhoto -AutoPhotoDelay=10`): the photo at
  10 s is black (every pixel 0) and the quit logs `teleport fade: cleared (end play) while black`.
- **A timeout from an earlier hold** (review fix): `-MapTeleport=681800,-615700;682800,-615700
  -SpawnWaitTimeout=0`. The first teleport's hold times out at once (a legitimate `the hold timed
  out`); the second lands 1 km away where the cells are already loaded. Before the fix it faded in
  at once with `(the hold timed out)` too (`pre_stale.log`, and with `-TeleportFadeRadius=200000`,
  `pre_stale_r2000.log`, skipping the 2 s wait). After it: `(cells within 300 m loaded) after 0.00
  s black`, and with the 2 km radius `(cells within 2000 m still not all loaded after 2.0 s more)
  after 2.03 s black` (`r2_stale*.log`).
- **Black limit at a low frame rate** (review fix): the black-limit run with `t.MaxFPS 5`
  (`r2_blackcap_fps5.log`): `still held after 40.0 s black (real seconds, unpaused; 40.0 s by the
  wall clock since the travel)`, 200 frames; the ramp took 0.80 s out and 1.20 s in (0.1 s a
  frame at most).
- **Input during the fade** (`-MapTeleport=750000,0 -MapInputTest=fade -TeleportFadeRadius=200000`,
  no `-AutoPhoto`; the 2 km radius keeps the screen black 2 s after the set-down): 10/10, twice
  (`r2_input_fade.log`). With W and Shift held and the right stick pushed throughout, and Space, P,
  Enter, A and the right trigger tapped in each of the three phases, the player moved 0.00 cm,
  turned 0.000°, did not jump, sprint, enter photo mode or take a photo (10 presses logged as
  ignored); one second after the fade the same held input had walked them 1.7 m and turned them
  162°, and Space jumped.
- **Cancel** (`-MapTeleport=750000,0 -MapInputTest=cancel`): 5/5, three times (`r2_input_cancel.log`,
  `r2_arg_multi_input.log`). M reopened the map at 0.34 black, the fade held there while it was
  open, Escape closed it, the screen faded back in in 0.17 s and the player was 0.00 cm from where
  they started 3.7 s later.
- **Test-hook arguments:** an empty `-MapTeleport=` logs `-MapTeleport= has no points`, `1,,2`
  logs `1,,2 is not two numbers`; `-MapInputTest` with two points logs an error and runs the
  first only.
- `-MapInputTest=mouse` passed (10/10). `-MapInputTest=gamepad` first failed at the stick step
  (cursor 6.0–7.7 km from the target after 30 s, three runs), also with the WILD-19 code rebuilt
  unchanged: the map followed Slate's mouse moves for this Mac's resting pointer (see *Cursor*
  and *Traps*). After the fix it passed 13/13 in three runs, one at `t.MaxFPS 15` (69 ms frames):
  the speed check moved the cursor within 0.5% of its speed times the real time in all three
  (54–57 frames of 18–19 ms, and 15 frames of 69 ms), and the steering reached 1.4–1.5 m in
  1.4–2.1 s. With only the fix taken out, the test fails with the cursor held 7.1 km from the
  target, at the resting pointer. Logs: `Saved/WILD-20/final_*.log`, `regress_noguard3.log`.
  After the review fixes the gamepad test has a 14th check: the stick pushed, then every user's
  focus cleared before its release, the cursor must stay put (`SWildernessMap::OnFocusLost`
  forgets the stick). It passed 14/14 twice and `mouse` 10/10 (`r2_gamepad*.log`, `r2_mouse.log`);
  with the reset in `OnFocusLost` taken out the cursor drifted 2.2 km in 0.8 s and the test failed
  (`r2_regress_focuslost.log`).

Photos: `chain_r300_01.png` (half-way through the first fade-out), `_02` (half-way through the
first fade-in), `_03`–`_12` (each teleport just after its fade-in); `timeout30_*.png`;
`endplay_black_01.png` (black during a hold).

**Not done.** The fade waits only for World Partition cells, not for Nanite or texture streaming.
The camera-manager switch during a fade (it clears the old one's fade) is not exercised by any test.
The ten photos just after the fade-in show no blurred or missing trees, but a slower machine could
still show the near detail sharpening after the fade. Not tested by hand with a real mouse or
gamepad.

## Mac notes

- **Build the editor:**
  `"/Users/Shared/Epic Games/UE_5.8/Engine/Build/BatchFiles/Mac/Build.sh" WildernessEditor Mac Development -Project="$PWD/Wilderness.uproject" -WaitMutex`
- **Rendering.** The engine's Mac defaults already target Metal SM5 + SM6 with
  ray tracing, so no Mac section in `DefaultEngine.ini` is needed.
- **Game runs:** `UnrealEditor.app/Contents/MacOS/UnrealEditor <uproject> [map] -game -windowed -ResX=1920 -ResY=1080 ...`.
- **Shutdown crash.** On the Mac the editor crashes during its own shutdown
  (Slate / ICU teardown), after the save, and the crash reporter shows a dialog
  and uploads a report. The build scripts therefore end with
  `unreal.WildernessBuildLibrary.quit_editor_now()`, which flushes the log and
  exits with code 0 without the engine shutdown. Use it, not
  `quit_editor()`, in new editor scripts.
- **LFS in a worktree:** run `git lfs checkout` there to materialise the maps.
- **Python venv** (for `prepare_terrain.py`, `prepare_vegetation.py` and
  `make_test_heightmap.py`; and numpy and Pillow for `nature_placement.py`, which
  `build_tetons.sh` and `build_nature.sh` run first, and for `check_nature.sh`'s lake
  count; the scripts use the venv when it exists, else `python3`):
  `uv venv Tools/.venv --python 3.12`, then
  `uv pip install --python Tools/.venv/bin/python numpy scipy tifffile imagecodecs pillow scikit-image`.

## Keeping Fab content out of git

The repo is public; Fab / Megascans assets are not redistributable, and neither are
HLOD meshes and textures built from them. After cloning, run once (also in a new
clone; all worktrees of a clone share it):

    sh Tools/install_hooks.sh

- `.gitignore` covers `Content/Fab/` (where the Fab plugin imports), `Content/Megascans/`,
  `Content/MSPresets/` (also inside a plugin's `Content/`) and any `HLOD` / `HLODs` / `__HLOD__` folder under a `Content/`.
- The hook goes in the shared `.git/hooks`, not `core.hooksPath`, so the Git LFS hooks
  keep running. It refuses a commit that stages a file under those folders, or a
  `.uasset` / `.umap` whose name table has the class `WorldPartitionHLOD` (the built HLOD actor), `HLODActorExternalResources` (its separate resources package with the meshes, materials and textures) or `HLODProxy`. Unstage both HLOD packages if it trips.
  The check reads the real bytes through the LFS object store (the staged blob is only a
  pointer). The HLOD *layer* assets (`Tetons_HLODLayer_*`) are class `HLODLayer`: allowed.
- **Adding a Fab pack safely.** The editor's Fab plugin imports into `Content/Fab/`; a
  pack added from the Epic Games Launcher ("Add to Project") lands in
  `Content/<PackName>/`. Both are git-ignored: `.gitignore` ignores every top-level
  `Content/` entry except the project's own folders. Leave packs where they land and
  put their paths in `Tools/nature_assets.json`. The check also fails on any top-level `Content/` entry that is not in
  `OWN_CONTENT_DIRS` (top of `Tools/check_fab.py`: Maps, Terrain, Water, Nature, PCG,
  `__ExternalActors__`, `__ExternalObjects__`, Test), so a Launcher pack cannot be
  committed even with `git add -f`.
- **Adding our own top-level `Content/` folder:** add its lowercase name to
  `OWN_CONTENT_DIRS` and a `!/Content/<Folder>/` line to `.gitignore` in the same commit
  (`Tools/test_nature_assets.py` checks the two lists match).
- Built HLODs (WILD-7) land as actor packages under `Content/__ExternalActors__/` with
  hashed names, the merged mesh inside (see *Streaming and HLODs*), so no `.gitignore` line
  can match them; the actor-class test is what keeps them out. The `HLOD`-named folder rule
  stays for the other place the engine can save HLOD resources.

## Traps already hit (don't repeat)

- **Imported textures can carry this Mac's home folder.** An Interchange import (the
  editor's default) stores the absolute source path in the asset. `T_GroundLayers`,
  `T_GroundCover` and `T_TerrainDefault_Masks` had it until WILD-8; `build_ground.py` now
  imports with the classic `TextureFactory` (relative path only), re-imports a texture that
  still has Interchange import data, and fails if a saved `/Game/Terrain` texture holds a
  `/Users/` path. Check a map commit with
  `git diff --cached --name-only -- '*.uasset' '*.umap' | xargs grep -l /Users/`.
- **`-nullrhi` landscape builds save flat terrain.** Edit layers merge on the GPU.
  The importer writes heights explicitly into edit layer 0 and calls
  `ForceUpdateLayersContent`. `build_tetons.py` checks Grand Teton, Mount Moran
  and the Jenny shore against the DEM, before and after the save.
- **Streaming.** With World Partition streaming on, the player spawned before the
  terrain streamed in and fell through it. Now the terrain is always loaded and the
  player waits for the cells around the spawn point (see *Streaming and HLODs*).
- **HLOD setups made from code** (`UWildernessBuildLibrary::SetStreamingGrid`). The HLOD
  partition copied from the main partition keeps the main partition's name; unless it is
  renamed to the setup's name, every HLOD actor gets the invalid grid
  `MainPartition:MainPartition` ("has an invalid runtime grid" in the editor log) and never
  streams in, so the game shows no far forest though the build succeeded.
- **Impostor bake (WILD-23).**
  - Scene captures of Nanite meshes render nothing in a `-ExecutePythonScript` run (it runs
    before the editor ticks). `bake_impostors.sh` runs the script with `-ExecCmds="py ..."`
    and does the work from `unreal.register_slate_post_tick_callback`, capturing for 90
    ticks before the kept capture. Saving textures can tick Slate from inside the callback;
    the callback guards against running inside itself.
  - Nanite simplifies the needles away when a tree is drawn small: a 256-pixel capture of a
    20 m tree showed only the trunk. The bake captures at about 2 cm a pixel.
  - A render target saved as a texture with sRGB on, or sRGB changed afterwards, trips
    `MipView.GammaSpace == LayerData.SourceGammaSpace` and crashes the editor. The colour
    atlas is linear and stores the square root of the base colour (the material squares it).
  - `StaticMesh.build_from_static_mesh_descriptions` on a mesh that is already loaded and
    built crashes ("A FRenderResource was deleted without being released first"); a rebake
    deletes the quad mesh and makes it anew. `StaticMeshDescription.create_polygon` takes
    no vertex list from Python: use `create_triangle`.
  - The texture streamer judges the detail a mesh needs from its UVs, which on the quad span
    the whole atlas while the material reads one picture of it: it kept the atlas at low
    mips and the impostors faded out away from the editor camera. The atlases are
    `never_stream` (about 56 MB for the five meshes).
  - Averaged into small mips, a thin crown's coverage falls under the 0.5 cut-off: the far
    forest thinned to nothing past about 2 km. The material reads at most mip 2
    (`MAX_MIP`); the coverage texture also has `do_scale_mips_for_alpha_coverage` on its
    blue channel.
  - The material picks the mip from the view being drawn (`ResolvedView`), so shadow views
    and scene captures use their own pixel size. An orthographic view (a directional
    light's shadow) needs its own branch: its projection scale is not divided by distance.
    Without the branch the impostors vanished from orthographic captures.
- **`MaterialEditingLibrary.delete_all_material_expressions` leaves about half the nodes**
  (UE 5.8). Rebuilding a material with it piled up old nodes until it failed with "only one
  Landscape Grass node"; `build_ground.py` calls it until none are left.
- **`Texture.Sample` in a material's Custom HLSL fails the ray-tracing hit shaders** ("Opcode
  Sample not valid in shader model lib_6_6(closesthit)"): use `SampleGrad` or `SampleLevel`.
- **Landscape grass keeps no per-instance data on the CPU.** `GetInstanceCount` and
  `GetOverlappingBoxTransforms` return nothing for grass components; only the cluster tree
  (`ClusterTreePtr`: bounds and instance count of each leaf) is there, which is what the
  `-GroundCoverCheck` reads.
- **Opening a streamed map from a script.** The editor loads none of the streamed actors,
  so `get_all_level_actors()` misses the nature cells; call `streaming.load_all_actors()`
  first (`build_nature.py` and `check_nature.py` do).
- **Water-plugin lakes from code** (all handled in
  `UWildernessBuildLibrary::CreateWaterBodyLake`):
  - Spawn through the plugin's actor factory, not `SpawnActor`, or the lake has
    no materials and renders `WorldGridMaterial`.
  - After setting spline points, call `UpdateBounds()` on the spline. Otherwise
    its cached bounds stay at the default 70 × 95 m spline and the lake renders
    as a small patch at its centroid.
  - Then call `UpdateWaterBodyRenderData()`, or the static mesh used outside
    the zone's tessellation window stays at the default size.
  - The editor adds a `WaterBrushManager` with the first lake even with
    `bAffectsLandscape` off. Left in, it clamped the whole terrain into a
    roughly 120 m band at save. `build_lakes()` deletes it.
  - `WaterWavesAsset` isn't exposed to Python, so each lake gets its own waves
    through `SetGerstnerWaves`.
  - The zone's water info texture masks each lake's edge. At the default 1024²
    (about 20 m per texel over the map) lakes whose shore meets flat ground get a
    staircase edge; the zone uses 4096² (about 5 m). The GPU memory this costs
    wasn't measured (RHI memory stats read 0 in this build); an estimate is
    128–256 MB.
- **Shoreline "folded under".** Outside a lake's shoreline the plugin keeps the
  water at lake level, but pushes it under the ground wherever the ground is at or
  below the water; the drop shows as a fold at the shore. The DEM's flat lake area
  extended past our simplified shoreline, and the old mask-based carve dug outside
  it, so the ground beside the shore sat at or below the water. A steep step at the
  shore (over ~0.5 m across one 2.5 m quad) also shows as dark wedges, because the
  water info texture (4096 texels over 20 km) knows the shoreline only to ~5 m; the
  ground has to cross the water level gently.
  `terrain_shores.py` fixes this in the heightmap. If a new water body shows the
  fold, check the ground just outside its shoreline first.
- **`-ExecutePythonScript` exits as soon as the script returns**, so editor tick
  callbacks registered from the script never run. Do the work synchronously.
- **`MaterialEditingLibrary.delete_all_material_expressions` doesn't delete custom
  output nodes.** Rebuilding `M_LakeWater` left two Single Layer Water outputs,
  the material failed to compile, and the lakes rendered as the grey checker.
  `wilderness_water.py` now deletes every node explicitly.
- **`-ExecutePythonScript` editor runs exit with code 5 even on success.** The
  engine's self-test "Error" log lines cause it. Judge a run by the script's own
  log lines (`LogPython: Wilderness...`, `LogWildernessBuild`).
- **Every full map rebuild rewrites about 400 MB of LFS objects.** GitHub LFS
  quota is finite, so don't push map rebuilds casually. The forests and rocks add
  roughly 600 MB more (the nature cells' external actors), and `Tools/build_nature.sh`
  rewrites all of it.
- **Fab materials without the instanced-mesh usage flag** (WILD-6). The Pinus_Contorta
  materials were saved without "used with instanced static meshes", so on instanced
  components they render the default material in `-game`. The editor hides this: the
  first time it registers such a component it sets the flag in memory, so the trees look
  right in the editor and in any check run after that. `build_nature.py` therefore loads
  every nature mesh and fixes its materials before it opens the map (copies in
  `Content/FabUsageFixes/`, see FAB_ASSETS.md), and its wrappers start the editor on the
  small Wilderness map.
- **Instanced cull distances** (WILD-6, WILD-21). An instanced mesh's near limit is its
  *min draw distance* (`InstanceMinDrawDistance`). Its *start cull distance* is where
  instances begin to fade out, and the Nanite scene proxy does not read it at all (it keeps
  only `MinDrawDistance` and `EndCullDistance`). Until WILD-21 the billboards had their
  55 m in the start cull distance, so every billboard also drew from 0 m, inside each
  near pine: its horizontal top card showed as a flat disc halfway up the trunk, and its
  vertical cards made the near trees look flat. Both distances do nothing unless an end
  distance is set too, so the billboards get one past the map's diagonal.
  `streaming.hlod_use` picks the far components (impostors since WILD-23, else billboards)
  for the HLOD merge by the same min draw distance (and an end distance past
  `LOADING_RANGE_M`, which leaves out the band billboards); with the wrong property it finds none, and the build makes only the 106
  instancing HLODs instead of 223 (no far forest).
  A plain `UInstancedStaticMeshComponent` drawn without Nanite ignores both distances
  (only the HISM and Nanite scene proxies apply them), so `AddMeshInstances` always
  makes HISMs. Check a cull change with a photo: `ShowFlag.NaniteMeshes 0` in
  `EXTRA_CMDS` shows only the non-Nanite meshes.
- **Nanite skeletal meshes cost per instance every frame** (WILD-6). The Himalayan cedars
  (meant for engelmann_spruce) are skinned; as `UInstancedSkinnedMeshComponent`s, 532,000
  of them took about 35 ms of game thread and 20–25 ms of render thread a frame, with no
  animation and with the component tick off. The spruce use the lodgepole meshes until a
  static spruce pack is added. `primary_component_tick.can_ever_tick` isn't writable
  from Python; `AddMeshInstances` turns the tick off in C++.
- **Slate sends mouse moves while the pointer is at rest** (WILD-20). Every frame or two while
  the pointer is over the game window (`-RenderOffscreen` runs too), the widget under it gets
  `OnMouseMove` with a zero cursor delta at the pointer's position. The map set its cursor from
  every move, so with the pointer resting on the picture the gamepad stick could not move the
  cursor: `-MapInputTest=gamepad` failed with the cursor stuck 6.0–7.7 km from the target, at
  wherever this Mac's pointer was, and passed when the pointer happened to be off the picture.
  Act on a mouse move only when its cursor delta is not zero. Simulated-input runs also get the
  real mouse of whoever is using the Mac; the gamepad test has the map ignore its moves during the
  stick steps.

## Frame rate

`Tools/view_check.sh` on the Apple M5 Max, rendered off-screen at 1920x1080 with vsync
off. Average fps over 10 s.

**Distant terrain (WILD-18, 2026-12-10).** Two `view_check.sh` runs with the distant
terrain, GitHub Actions jobs loading the Mac (see *Distant terrain* for the A/B). Average
fps / 1% low: jenny_lake_shore 57.4 / 44.4 and 60.8 / 47.2; sagebrush_flats 55.2 / 43.3
and 49.4 / 9.9; forest_edge 58.5 / 23.2 and 57.4 / 45.3; alpine_lake 67.5 / 50.6 and
56.4 / 10.0; grand_teton_slope 86.7 / 58.8 and 78.5 / 53.6. The 1% lows under 25 came
with single frames of 95–305 ms in runs where other jobs held the GPU.

**Pine impostors past 55 m (WILD-23, 2026-12-10).** Interleaved runs, the map before and
after the rebuild swapped between runs, 15 s warm-up and 8 s measured, CSV median GPU time
over the second half of each run; GitHub Actions jobs kept the 1-minute load at 14–23.

| View | Before (GPU ms) | After (GPU ms) | Change of medians |
|---|---|---|---|
| sagebrush_flats | 13.56, 13.47, 13.35 (median 13.47) | 14.18, 14.39, 13.47 (median 14.18) | +0.71 ms |
| forest_edge | 13.51, 13.57, 14.55 (median 13.57) | 14.20, 13.83, 14.17 (median 14.17) | +0.60 ms |

One `stat gpu` run at sagebrush_flats each way put the rise in Nanite's visibility buffer
(4.18 → 4.50 ms), Nanite's base pass (0.58 → 0.71 ms) and the shadow depths (0.63 → 0.76 ms):
the impostor quads are masked, so Nanite rasterises them in its slower programmable path.
alpine_lake (no pines in view) ran 63.6 / 38.7 fps with the old map and 58.8 / 65.2 fps
with the new one in two interleaved pairs at load 14–25: the machine's load, not the map,
set its frame rate that morning.

**Pine impostors in the HLODs: merged or instanced (WILD-23 review, 2026-12-10).** Three
interleaved rounds of three maps: before WILD-23, impostors merged into the HLODs (as
built), and impostors as HLOD instances. Same method as above; the 1-minute load was 5.4–8.6,
and other programs kept the GPU busier than in the run above (GPU times about 5 ms higher
in every map).

| View | Map | GPU ms (median) | Frame ms (median) |
|---|---|---|---|
| sagebrush_flats | before | 18.70, 18.55, 17.75 (18.55) | 22.47, 22.44, 21.49 (22.44) |
| sagebrush_flats | merged | 19.23, 19.97, 18.74 (19.23) | 23.51, 24.51, 23.04 (23.51) |
| sagebrush_flats | instanced | 18.36, 18.09, 17.81 (18.09) | 25.42, 24.57, 24.42 (24.57) |
| forest_edge | before | 19.05, 19.03, 18.16 (19.03) | 21.23, 21.09, 20.06 (21.09) |
| forest_edge | merged | 19.47, 19.02, 18.15 (19.02) | 21.28, 20.86, 19.85 (20.86) |
| forest_edge | instanced | 18.19, 17.51, 17.27 (17.51) | 27.55, 26.91, 25.99 (26.91) |

The frame time equals the render thread's time in every run, so these runs are bound by
the render thread, and the instances cost it 1–6 ms. The HLODs stay merged.

**Billboards no longer drawn inside the near pines (WILD-21, 2026-12-09).** Interleaved
runs, the map before and after the rebuild swapped between runs, 15 s warm-up and 8 s
measured, CSV median GPU time over the second half of each run; the 1-minute load was
5–14 and other programs kept the GPU about 30% busy.

| View | Before (GPU ms) | After (GPU ms) | fps before / after (means) |
|---|---|---|---|
| forest_edge | 14.45, 13.77, 14.19 (median 14.19) | 14.29, 13.30, 13.79 (median 13.79) | 65.7 / 64.9 |
| sagebrush_flats | 12.93, 11.89, 12.53, 12.59, 12.34 (median 12.53) | 13.12, 12.20, 12.96, 13.34, 12.77 (median 12.96) | 62.3 / 61.0 |

forest_edge has no tree within 50 m, and its GPU time fell by 0.2–0.5 ms in each pair.
sagebrush_flats looks into the trees at 14–55 m, and its GPU time rose by 0.2–0.75 ms in
each of the five pairs (median 0.4 ms). Why is not measured; one guess is that the
billboard cards in front used to hide more of the foliage behind them.

**Billboards from 20 m, top cards hidden to 120 m, against `MaxPixelsPerEdge` 2 and 3
(WILD-21, 2026-12-09).** The fix above left the pines at 25–55 m bare (see *Known
issues*). Interleaved runs as above, three rounds of four maps: the map before WILD-21;
the map as built now; and, for the two `MaxPixelsPerEdge` options, a map with billboards
from 55 m (top cards hidden to 120 m) run with `r.Nanite.MaxPixelsPerEdge` 2 or 3. GitHub
Actions runners on the same machine kept the 1-minute load at 4–36, so whole rounds moved
by up to 3 ms together; compare within a round.

| View | Round | Before WILD-21 | Now | Billboards from 55 m, MPPE 2 | MPPE 3 |
|---|---|---|---|---|---|
| forest_edge | 1 | 16.42 | 15.82 | 16.73 | 17.17 |
| forest_edge | 2 | 17.69 | 16.91 | 17.44 | 16.87 |
| forest_edge | 3 | 13.47 | 13.42 | 14.74 | 14.00 |
| sagebrush_flats | 1 | 14.44 | 13.60 | 15.98 | 15.73 |
| sagebrush_flats | 2 | 15.01 | 14.53 | 14.46 | 14.80 |
| sagebrush_flats | 3 | 11.90 | 10.67 | 12.31 | 12.30 |

(GPU ms, CSV median over the second half of each run.) The map as built now was faster
than the map before WILD-21 in all six pairs (0.05–1.23 ms; the billboards used to draw
from 0 m). `MaxPixelsPerEdge` 2 was slower than now in five of six (−0.07 to +2.38 ms) and its
pines still looked thinner at sagebrush_flats; 3 left them mostly bare.

**After the exposure setting reached `[SystemSettings]` (WILD-5 review, 2026-12-09), two
runs: not met.** Until this fix `r.AutoExposure.IgnoreMaterials=1` sat under the wrong
ini section and never applied, so the two runs further down ran without it. Run 1 started
at load 6.1 with the GPU 30% busy from other programs and ran at load 6.1–12.1 (median
8.9); run 2 started at 7.2 with the GPU 31% busy and ran at 5.0–7.2 (median 6.1).

| View | Run 1 | Run 2 | 1% low (run 1 / run 2) |
|---|---|---|---|
| jenny_lake_shore | 68.9 | 59.8 | 52.7 / 45.4 |
| sagebrush_flats | 61.2 | 57.9 | 51.0 / 44.0 |
| forest_edge | 57.4 | 62.2 | 40.9 / 47.8 |
| alpine_lake | 69.4 | 71.7 | 50.1 / 51.9 |
| grand_teton_slope | 92.7 | 90.2 | 64.0 / 61.7 |

Reports: `Saved/ViewCheck/20261209_193154.txt` and `20261209_195241.txt`. The setting
itself costs at most 0.3 ms of GPU time a frame (CSV medians, setting on / off):
sagebrush_flats 12.03 / 12.03 ms, alpine_lake 11.21 / 10.90 ms, forest_edge 13.39 and
14.68 / 13.23 ms. forest_edge's GPU time with the setting matches the cloud A/B below
(13.22, 13.40 ms). The fps drop against the runs below follows the machine, not the
build: the same forest_edge view with the same setting ran at 68.7 fps and, six minutes
later, at 51.5 fps.

**With textured ground, ground cover and cheaper clouds (WILD-5, 2026-12-09), two runs.**
Each run started once the 1-minute load had stayed under 8 for 30 s. Run 1 started at load
6.0 with the GPU 30% busy from other programs (`ioreg` "Device Utilization %", no Unreal
running) and ran at load 6.0–12.2 (median 8.4); run 2 started at 7.7 with the GPU 32% busy
and ran at 6.1–10.3 (median 8.1).

| View | Run 1 | Run 2 | 1% low (run 1 / run 2) |
|---|---|---|---|
| jenny_lake_shore | 68.9 | 69.4 | 53.1 / 53.2 |
| sagebrush_flats | 65.9 | 65.8 | 51.9 / 50.6 |
| forest_edge | 69.2 | 69.5 | 46.8 / 53.0 |
| alpine_lake | 82.1 | 84.9 | 63.0 / 62.2 |
| grand_teton_slope | 104.3 | 105.0 | 70.6 / 72.0 |

Reports: `Saved/ViewCheck/20261209_184736.txt` and `20261209_185239.txt`. Every view is
over 60 fps in both runs. What made the difference is the clouds' self-shadow samples:
`ShadowViewSampleCountScale` 0.3 on the cloud component (engine default 1), set by
`Tools/build_tetons.py` and `Tools/build_starter_map.py`. A/B runs at fixed views, 8 s,
CSV medians (`r.GPUCsvStatsEnabled 1`; the cloud passes are `VolumetricCloud`,
`VolCloudReconstruction` and `VolCloudComposeOverScene`):

| Setting (on top of the WILD-15 ones) | View | GPU frame ms | Cloud ms | fps |
|---|---|---|---|---|
| none | sagebrush_flats | 13.71, 13.70, 13.70 | 4.79, 4.72, 4.72 | 57.8, 57.6, 57.3 |
| `ShadowViewSampleCountScale` 0.5 | sagebrush_flats | 13.09, 12.31, 12.29 | 3.59, 3.53, 3.51 | 62.7, 62.8, 62.5 |
| `ShadowViewSampleCountScale` 0.3 | sagebrush_flats | 11.85 | 3.04 | 65.2 |
| none | forest_edge | 15.80, 15.37 | 5.73, 5.68 | 59.3, 60.7 |
| `ShadowViewSampleCountScale` 0.3 | forest_edge | 13.22, 13.40 | 3.76, 3.72 | 67.7, 69.6 |
| `ViewSampleCountScale` 0.5 | sagebrush_flats | 12.66 | 3.78 | 61.6 |
| `ViewSampleCountScale` 0.25 | sagebrush_flats | 10.93 | 2.15 | 69.2 |
| `r.VolumetricCloud.ViewRaySampleMaxCount` 40 | sagebrush_flats | 12.25 | 3.27 | 62.7 |
| `ShadowViewSampleCountScale` 0.5 + `ViewRaySampleMaxCount` 48 | sagebrush_flats | 11.65 | 2.78 | 66.3 |
| `r.VolumetricCloud.Shadow.ViewRaySampleMaxCount` 8 | sagebrush_flats | 13.37 | 4.33 | 59.6 |
| `r.VolumetricCloud.SkyAO 0` | sagebrush_flats | 13.75 | 4.80 | 57.7 |
| `r.VolumetricCloud.EmptySpaceSkipping 1` | sagebrush_flats | 13.72 | 4.79 | 53.5 |

Fewer self-shadow samples left the clouds' grain unchanged (mean absolute high-frequency
detail in the sky 0.146–0.148 against 0.147, out of 255) and the sky within 0.7/255 of
the default on average; the cloud interiors are slightly brighter. Fewer view samples
(`ViewSampleCountScale`, `ViewRaySampleMaxCount` under 64) made the cloud edges grainy
(0.17–0.31), so they were not kept. `r.VolumetricRenderTarget.Mode` was not changed: the
default (0) already traces at quarter resolution, and WILD-15 found mode 2 softer.
To change the scale in an existing map without rebuilding it, set it on the Clouds actor's
component in the editor (or with `set VolumetricCloudComponent ShadowViewSampleCountScale
0.3` in a game run, to try a value).

**Before the cloud change (WILD-5, same day), two runs: not met.**
Each run started once the 1-minute load had stayed under 8 for 30 s. Run 1 ran at load
5.4–7.4 (median 6.5), run 2 at 5.0–9.7 (median 7.8). With no Unreal process running, other
programs (Screen Sharing, WebKit, WindowServer) kept the GPU 32–33% busy (`ioreg`
"Device Utilization %"), so these numbers are lower than on an idle GPU.

| View | Run 1 | Run 2 | 1% low (run 1 / run 2) |
|---|---|---|---|
| jenny_lake_shore | 64.4 | 64.7 | 50.6 / 50.7 |
| sagebrush_flats | 58.0 | 59.3 | 46.6 / 47.5 |
| forest_edge | 57.5 | 59.5 | 44.8 / 46.7 |
| alpine_lake | 67.0 | 71.9 | 49.4 / 54.0 |
| grand_teton_slope | 88.1 | 87.6 | 60.9 / 61.2 |

Reports: `Saved/ViewCheck/20261209_174343.txt` and `20261209_174824.txt`. sagebrush_flats
and forest_edge missed 60 fps by 0.5–2.5 fps.

What the ground cover costs at sagebrush_flats (8 s runs, interleaved, CSV median GPU
time): grass on 56.5 and 56.4 fps (GPU 14.3 and 13.7 ms) against grass off 58.6 and 58.1
fps (13.1 and 13.3 ms), so about 2 fps or 0.6–0.8 ms. Of that, the wind's velocity
writes cost about 0.36 ms and the grass shadows about 0.16 ms
(`r.Velocity.EnableVertexDeformation 0` 57.6 fps, `grass.DisableDynamicShadows 1` 57.8,
both 58.5, against 56.5). The grass types now cast no dynamic shadow and stop waving past
15 m. The GPU frame at that view: volumetric clouds 4.8 ms, Nanite visibility buffer
2.6 ms, Lumen screen probes 1.0 ms, shadow depths 0.8 ms, volumetric fog 0.6 ms, base
pass 0.6 ms. The render thread spends about 10.5 ms a frame waiting for occlusion
results from the GPU (`r.AllowOcclusionQueries 0` cut it to 4.9 ms but left the frame
rate the same), so the GPU is the limit. Not kept: `r.HZBOcclusion 1` (43.6 fps),
`r.Visibility.TaskSchedule 0` (no change).

Fps alone could not resolve the remaining 0.5–1 ms: with the other programs keeping
the GPU 29–43% busy, the same setting measured 50–58 fps from run to run, so
`r.VolumetricFog 0`, `grass.DensityScale 0.5` and `0.6`, and `grass.CullDistanceScale 0.7`
all fell inside that spread. The CSV's GPU frame time is far steadier (13.70–13.71 ms in
three default runs), so compare settings by that.

**With streaming and HLODs (WILD-7, 2026-12-09), two runs.** Forests and rocks as in
WILD-6 but every billboard drawn (no thinning), cells streamed within 1.5 km, merged-
billboard HLODs past that. Each run started once the 1-minute load had stayed under 8 for
30 s; run 1 started at 6.8 and ended at 7.7, run 2 ran at 6.4–9.2 (median 8.0).

| View | Run 1 | Run 2 | 1% low (run 1 / run 2) |
|---|---|---|---|
| jenny_lake_shore | 65.5 | 66.1 | 50.8 / 51.1 |
| sagebrush_flats | 61.9 | 62.7 | 48.9 / 49.8 |
| forest_edge | 64.8 | 66.9 | 50.3 / 52.1 |
| alpine_lake | 75.0 | 83.9 | 56.1 / 62.1 |
| grand_teton_slope | 89.7 | 98.9 | 61.5 / 69.8 |

Reports: `Saved/ViewCheck/20261209_140616.txt` and `20261209_141530.txt`. Every view is
over 60 fps in both runs, which closes WILD-6's frame-rate criterion. sagebrush_flats has
the least headroom (about 2 fps), so check it first after adding ground cover. Without
the packs and HLODs (E3), sagebrush_flats and forest_edge ran at 82 and 80 fps (3 s each).

**With forests and rocks (WILD-6, 2026-12-09), two runs.** The machine was shared with
other busy sessions: the 1-minute load was 7–10 at the start of each run and rose to
9–13 during it. Treat the 1% lows of run 2 (160 ms hitches) as interference.

| View | Run 1 | Run 2 | 1% low (run 1) |
|---|---|---|---|
| jenny_lake_shore | 63.7 | 57.2 | 49.3 |
| sagebrush_flats | 59.4 | 46.2 | 46.9 |
| forest_edge | 59.7 | 58.3 | 47.3 |
| alpine_lake | 76.1 | 76.7 | 59.0 |
| grand_teton_slope | 92.4 | 87.2 | 66.3 |

Reports: `Saved/ViewCheck/20261209_123750.txt` and `20261209_124700.txt` (measured before
the placement grid was extended to the map's east and south edges, which adds a strip of
instances there). At the time WILD-6's frame-rate criterion (60 fps at every view, two runs) was not met
at sagebrush_flats and forest_edge, and only in one run at jenny_lake_shore; the user
decided against thinning the forest further, and WILD-7 (above) met it with streaming and
HLODs. What the trees cost, measured at forest_edge: hiding the Nanite meshes
(`showflag.NaniteMeshes 0`) raises it from about 57 to 74 fps; hiding the non-Nanite
rocks changes nothing; turning off virtual shadow maps, `r.Nanite.MaxPixelsPerEdge=8`,
`r.ViewDistanceScale=0.3` or `r.SceneCulling=0` change nothing. The scene holds 3.2 million
instances (`GPUSceneInstanceCount`). Thinning the billboards (fewer instances) helped,
fewer pixels per triangle did not, so the cost appears to follow the instance count;
the likely fix is fewer instances in the scene: World Partition streaming
and HLODs (WILD-7), which would keep only nearby cells' trees loaded and draw far forest
as merged meshes.

**Bare terrain (2026-12-08, with the WILD-15 settings below), two runs:**

| View | Run 1 | Run 2 | 1% low (run 2) |
|---|---|---|---|
| jenny_lake_shore | 84.0 | 83.5 | 60.9 |
| sagebrush_flats | 80.3 | 80.8 | 60.2 |
| forest_edge | 78.8 | 78.7 | 59.3 |
| alpine_lake | 96.2 | 96.2 | 67.5 |
| grand_teton_slope | 109.8 | 110.1 | 77.6 |

Reports: `Saved/ViewCheck/20261208_233613.txt` and `20261208_233945.txt`.

**Before (WILD-2 baseline), two runs:**

| View | Run 1 | Run 2 | 1% low (run 2) |
|---|---|---|---|
| jenny_lake_shore | 51.6 | 56.7 | 39.4 |
| sagebrush_flats | 47.9 | 52.6 | 37.2 |
| forest_edge | 51.4 | 52.6 | 37.3 |
| alpine_lake | 61.4 | 60.7 | 40.5 |
| grand_teton_slope | 71.3 | 70.4 | 44.4 |

A 1920x1080 window doesn't fit the MacBook screen (1728x1117 points), so in a
window the game renders smaller and runs faster than these numbers.

### Where the frame time went (WILD-15)

The game is GPU-bound: at sagebrush_flats the game thread takes 1.4 ms and the GPU
17–19 ms a frame (CSV profile, median). **The volumetric clouds took about 8.5 ms of
that**: with `r.VolumetricCloud 0` the GPU frame fell to 9.9 ms. Everything else
(Lumen, shadows, water, fog, TSR, post) is the other ~10 ms, and no single setting
there saved more than 1 ms.

The settings are in `Config/DefaultEngine.ini` `[SystemSettings]` (editor, `-game` runs
and packaged builds), each with a comment. GPU time is the CSV median at
sagebrush_flats, compared with a default run in the same session:

| Setting | GPU time saved | Why |
|---|---|---|
| `r.VolumetricCloud.ViewRaySampleMaxCount=64` (default 768) | about 3 ms (19.0 vs 21.8 ms alone; 14.1 vs 16.8–18.4 ms in a later session) | Fewer ray-march steps on long rays towards the horizon. 256 and 128 saved 0 and about 1 ms. |
| `r.VolumetricCloud.ShadowMap=0` | 2.8 ms (14.3 → 11.4 ms with the other settings) | Turns off the cloud shadow map on the sun. No cloud shadow was visible on the ground at any test view (photos differ by under 2/255 on average). The game now draws cheaper moving cloud shadows itself (WILD-16, see *Cloud shadows*). |
| `r.SkyLight.RealTimeReflectionCapture.VolumetricCloudResolutionDivider=2` and `...TimeSlice.SkyCloudCubeFacePerFrame=1` | about 0 ms on average; 1% low 43 → 52 fps in a single-setting A/B run (the final tables below include all three settings) | The real-time sky light capture traced clouds in all six cube faces on its update frames, which made the periodic slow frames. |

All three together: 11.4 ms against 16.8–19.1 ms for default runs (about 6–7 ms,
sagebrush_flats 52 → 80 fps). Every view gained 26–40 fps (run 2 against run 2).
Side by side with the WILD-2 photos the five views look the same; at 100% zoom the
clouds over grand_teton_slope show slightly more grain (the lower sample cap).

**Tried and not kept** (GPU time change at sagebrush_flats):

- `r.VolumetricRenderTarget.Mode 2` with `r.VolumetricRenderTarget.Scale` 0.5–0.7: saved
  2.5–4 ms more, but the clouds were visibly softer. Mode 2 at scale 1 cost 2 ms more;
  `r.VolumetricRenderTarget 0` cost 9 ms more.
- No change (under 1 ms): cloud shadow-map resolution 1024 and 64 samples,
  `r.VolumetricCloud.SkyAO 0`, `Shadow.ViewRaySampleMaxCount 16`, `EmptySpaceSkipping 1`,
  `DisableCompute 1`, `DistanceToSampleMaxCount 30`, `StepSizeOnZeroConservativeDensity 2`
  on top of the sample cap, `r.Lumen.HardwareRayTracing 0`, `sg.GlobalIlluminationQuality 2`,
  `r.Shadow.Virtual.Enable 0`, `ResolutionLodBiasDirectional 1`,
  `NonNanite.IncludeInCoarsePages 0`, `r.VolumetricFog.GridPixelSize 16`,
  `r.MotionBlurQuality 0`.
- About 1 ms but changes the clouds' look: `EnableAerialPerspectiveSampling 0` (distant
  clouds lose the atmosphere's haze), `EnableDistantSkyLightSampling 0` (cloud undersides
  greyer).
- Screen percentage: TSR's automatic screen percentage already renders below 1080p (a
  run at `r.ScreenPercentage 75` matched the default; 100 cost 5 ms more). 50 saved
  3 ms but blurs the whole image; left at the default.

### Measuring on the Mac (traps)

- **Close or wait out other heavy work.** Another process compiling (load average 15–35)
  dropped runs to 15–45 fps while the GPU time stayed the same: the game threads get
  starved. Check `uptime` first; run-to-run noise on a quiet machine is about ±1.5 ms of
  GPU time.
- **Per-pass GPU timings on Metal are not reliable.** An Unreal Insights trace
  (`-trace=gpu,frame -tracefile=x.utrace`, then
  `UnrealInsights -OpenTraceFile=x.utrace -NoUI -AutoQuit
  "-ExecOnAnalysisCompleteCmd=TimingInsights.ExportTimingEvents out.csv -threads=GPU0-Graphics0 -columns=TimerName,StartTime,EndTime,Duration,Depth"`)
  gives per-pass events, but they interleave: TSR showed 0.02 ms, and virtual shadow
  maps showed 0.5 ms in one trace and 5 ms in another, while turning them off saved
  under 1 ms. Use the trace to find candidates, and on/off A/B runs to measure them.
- **Whole-frame GPU time** comes from the CSV profiler: add `csvprofile start` to
  `EXTRA_CMDS`; the CSV in `Saved/Profiling/CSV/` has `GPUTime`, `GameThreadTime` and
  `RenderThreadTime` per frame. `-csvGpuStats` / `r.GPUCsvStatsEnabled` add no per-pass
  columns on Metal.
- Console variables queried through `-ExecCmds` (a name without a value) print nothing
  to the log.

## Known issues

- **The relief costs about 1.6 ms a frame** (WILD-17; 2.3 ms of GPU time): see *Close-up
  ground relief*, *Cost*. The Nanite landscape's own doubling of the frame time is fixed
  (one material, see *Traps* there). The editor viewport still pays for one Nanite
  material per landscape component (about 13 ms): the shared material is applied only in
  game and PIE worlds, so it is never saved into the map.
- **Relief shadows can lag the camera** (WILD-17). The relief and its fade depend on the
  camera's distance, but virtual shadow maps keep cached pages. Ground first drawn at
  50–70 m (no relief) can cast flat shadows after you walk up to it, until its pages are
  redrawn. Not visible in the still or walking photos; not tested at running speed.
- **`r.Nanite.VSMInvalidateOnLODDelta=1` is experimental and global** (WILD-17). It also
  covers the trees and every platform. On a GPU with a smaller Nanite streaming pool it
  could redraw shadow pages continuously; measured only on the M5 Max. The engine's
  throttle is `r.Shadow.Virtual.DeferredInvalidationBudget`.
- **Shared landscape material is set once** (WILD-17). `UWildernessNaniteLandscape` sets
  the overrides at BeginPlay and when a level streams in. If the engine rebuilt a proxy's
  Nanite mesh later in a PIE session (after a landscape edit), the overrides could point
  at the wrong slots; restart PIE after editing the landscape.
- **Dark line on the water.** A thin dark diagonal line sometimes shows across
  the water near the horizon when swimming. Likely a reflection or triangulation
  edge artefact; not investigated.
- **No sagebrush model.** The sagebrush is Light Foliage's grey shrub and two bushes,
  scaled down; a real sagebrush (Artemisia) model would look better.
- **Ground cover from the air.** Grass stops at 50 m and sagebrush at 100 m, so from a
  high view the flats are the textured ground only.
- **Billboard top cards.** The lodgepole billboards include a horizontal card about halfway
  up the tree. Since WILD-21 it is hidden within 120 m (`TOP_CARD_M`). Since WILD-23 the
  pines draw impostors past 55 m, so it shows only where no impostor is baked.
- **Impostors (WILD-23).** Up close (55–100 m) an impostor's crown is a soft, even blob:
  the pictures average the needles, so it lacks the gaps and dark depths of the real crown,
  and it reads slightly greyer than the near meshes.
- **Impostor shapes in the merged HLODs (WILD-23).** Past 1.5 km the impostors are merged
  meshes, which have no instance transform, so the vertex stage reads every tree's scale as 1.
  The stored corners are at the true scale s (pines 0.8–1.25, spruce 1.0–1.45), so each corner
  finds a different centre and the quad comes out a parallelogram, not a rectangle. Its centre
  is right. Simulating the shader (`G_HD` mesh, 1920×1080, 90° FOV, views 5–60° down, every
  yaw) gives:
  - width (2 − s)/s to 1 times the correct width: 0.38–1.00 at s = 1.45, 0.60–1.00 at 1.25,
    1.00–1.50 at 0.8;
  - top and bottom edges tilted by up to 2° (5° down), 10° (20°), 18° (40°) and 23° (60°) at
    s = 1.45, about half that at 0.8 and 1.25;
  - height within 1–10%;
  - corners off by at most 1.6 px at 1.5 km and 0.8 px at 3 km, where a tree is about 12 px
    and 6 px tall.

  Tried and not used: the impostors as HLOD instances (`streaming.hlod_use` "instance", the
  aspens' policy), which keeps each tree's transform and fixes the shapes. Its 1.2 km photo
  matched the merged one, and GPU time fell, but frame time rose because the render thread
  carries the extra instances: in three interleaved rounds against the merged map,
  forest_edge's median frame time rose from 20.86 to 26.91 ms and sagebrush_flats' from
  23.51 to 24.57 ms (GPU 19.02 → 17.51 ms and 19.23 → 18.09 ms).
- **Impostor cost and lighting (WILD-23).** The impostors cost about 0.6–0.7 ms of GPU time at sagebrush_flats and forest_edge (*Frame
  rate*), mostly Nanite rasterising the masked quads. They are out of ray tracing and the
  distance fields, so Lumen's hardware rays no longer hit the far pines (no visible change
  in the photos). A checkout that has the pack but has not run `Tools/bake_impostors.sh`
  shows no pines past 55 m in a map built with impostors. `build_tetons.ps1` (Windows) runs
  the same bake with the same timeout, but that path is untested: no Windows machine has run it.
- **Near pines thin out from about 20–25 m.** With `r.Nanite.MaxPixelsPerEdge=4` Nanite
  simplifies most of the pines' needle cards away from about 20–25 m, so on their own the
  full meshes there show trunks and branches with few needles. Since WILD-21 the
  billboards draw from 20 m over them and fill the crowns (see *Near and far*); the
  billboards' vertical cards read flatter than real needles. Tried and not used:
  `MaxPixelsPerEdge` 2 (slower and still thinner, see *Frame rate*) and 3 (mostly bare);
  Nanite "Preserve Area" on local copies of the meshes (dark flaps from the branch tips,
  about 4 fps lower at sagebrush_flats); "Voxelize" (needs `r.Nanite.AllowVoxels=1` and
  the pack's materials resaved with the voxel usage; rendered the crowns black); a clean
  switch to billboards at 20 m (flat cut-out trees from 20 m).
- **Far forest.** Past 1.5 km the forest is the cells' merged impostors (HLODs, WILD-23); at
  that distance a tree is a few pixels.
- **Engelmann spruce looks like lodgepole pine** until a static spruce pack is added.
- **Photos.** Captures are at window resolution. A high-res option
  (`HighResShot`-style) is still to do.
- **Leigh Lake's dilated water-info mesh is sometimes empty** after a build
  (`DilatedWaterInfoMeshComponent` with no mesh in the `test_water_plugin.py`
  log). Jenny is always fine and Leigh renders normally in photos; the effect,
  if any, would be at the shoreline. Not investigated.
- **The Water plugin is Experimental** in UE 5.8.
- **Small yellow-green blob in the water reflection** when swimming in Jenny
  Lake (the swimming view above, just below centre). Not investigated.

## Roadmap (agreed with the user, roughly in order)

1. ~~**Mac bring-up.**~~ Done; Water-plugin lakes also done.
2. **Ground cover and forests.**
   - Forests and rocks are placed (WILD-6, see *Forests and rocks*); terrain textures,
     grass and sagebrush too (WILD-5, see *Textured ground and grass*).
   - ~~Re-enable streaming with HLODs.~~ Done (WILD-7, see *Streaming and HLODs*).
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
