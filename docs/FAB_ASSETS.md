# Fab assets: what is used and what to add

`Tools/nature_assets.json` is the one table that says which Fab model each kind of
plant, rock and ground surface uses. Swap a model by editing its path there. Fab
assets are never committed (the repo is public), so each machine adds them itself.
A clone without them still opens and plays the map; the kinds are left out.

To see which kinds this checkout has, run the editor check (about 30 s):

    "/Users/Shared/Epic Games/UE_5.8/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor" \
        "$PWD/Wilderness.uproject" -ExecutePythonScript="$PWD/Tools/check_nature_assets.py" \
        -unattended -nullrhi -stdout -FullStdOutLogOutput | grep 'Wilderness nature'

The map build (`Tools/build_tetons.sh`) prints the same lines.

## In use (added from the Epic Games Launcher or the Fab window)

| Pack | Folder | Used for |
|---|---|---|
| Pinus Contorta (Lodgepole Pine), paid | `Content/Pinus_Contorta` | lodgepole_pine: six trees up close, their billboards far away; engelmann_spruce too, for now (see below) |
| Granite Formations Environment Kit, paid | `Content/GraniteFormations` | cliff_rock (20 large rocks), boulders (30 medium), scree (40 small); terrain_grass, terrain_dirt, terrain_rock (steppe grass, dry soil and rock texture sets) |
| Birch Tree Sample (FC) | `Content/FC_BirchTreeSample` | aspen (birch 01–08, white bark), aspen_young (saplings) |
| Light Foliage | `Content/Light_Foliage` | grass (4 clumps: SM_Grass_02, 03, 06, 08), wildflowers (SM_Flowers_01), sagebrush (SM_Shrub_01, a twiggy grey shrub, and SM_Bush_03, 04, scaled to 0.45–0.9 m) |
| Temperate Vegetation: Optimized Grass Library | `Content/PN_GrassLibrary` | grass (2 low clumps: lowGrass_04_02, 10_02) |
| Temperate Vegetation: Meadow Flowers | `Content/PN_MeadowFlowers` | wildflowers (flowers 04, 10, 17: tall ones, 50–65 cm) |
| Windswept Snow (Megascans surface, free) | `Content/Fab/Megascans/WindsweptSnow` | terrain_snow (see below) |

Grass, wildflowers and sagebrush are landscape grass (WILD-5, `Tools/build_ground.py`), so
their meshes must be static meshes, with few triangles and LODs: Unreal grows hundreds of
thousands of them around the camera. The table's picks are the static, ISM-ready meshes of
these packs (300–800 triangles for the shrubs, 70–220 for the grass clumps). Each mesh is
one more set of draw calls, so each kind keeps to a few. There is no
sagebrush model in the packs; SM_Shrub_01 is the closest grey-green shrub.

**Windswept Snow.** The Megascans surface is not a pack in `Content/`: the Launcher keeps
its download (8K JPEGs) in `FabLibrary/Windswept Snow-0bf606e0/`. `Tools/ground_cover.py
--snow` (run by `Tools/build_ground.sh` and `Tools/build_tetons.sh`) scales it to 2K and
packs occlusion, roughness and height into one texture like the Granite Formations sets;
`Tools/build_ground.py` imports the three textures to `/Game/Fab/Megascans/WindsweptSnow/`.
That folder is git-ignored and rejected by `Tools/check_fab.py` like every Fab folder. A
machine without the download keeps the plain white snow. The script reads only the Mac
Launcher's folder (`~/Library/Application Support/com.epicgames.eglv2/FabLibrary`), so a
Windows build (`build_tetons.ps1`) always gets the plain white snow.

Also added but not in the table: Pine Tree Pack (Imposter) (`Content/Pine_Imposter_Pack`)
and the animal packs (wildlife, WILD-F2).

**Removed: Megaplant Library (WILD-5).** Greasewood (once the sagebrush) and Himalayan Cedar
were Nanite Assembly assets, which UE 5.8 has turned off (the editor warned about them on
every load), and their meshes are skeletal (below). Nothing uses them, and the
`Content/Megaplant_Library` folder was deleted.

**Why engelmann_spruce uses the lodgepole meshes (WILD-6).** The Himalayan cedars (Megaplant
Library, since deleted) were Nanite *skeletal* meshes. They render as instanced skinned meshes (`UInstancedSkinnedMeshComponent`),
but every instance costs game-thread and render-thread time each frame whether it is on
screen or not: 532,000 spruce took about 35 ms of game thread and 20–25 ms of render thread
a frame (CSV profile at sagebrush_flats), with no animation playing and with 16x fewer
components. That is about 70 ns per instance, so a spruce-fir forest of them cannot reach
60 fps. The spruce-fir stands therefore use the lodgepole pine meshes (the taller variants,
scaled 1.0–1.45) and their billboards. The greasewood meshes were skeletal too, so the
sagebrush uses static shrubs instead (WILD-5).

**Materials made instanceable locally.** The Pinus_Contorta materials were saved without the
"used with instanced static meshes" flag, so instanced they render the default material.
`Tools/build_nature.py` copies each such material into `Content/FabUsageFixes/` (same
sub-path), sets the flag on the copy and points the instanced components at it. The pack
itself is never modified; `FabUsageFixes` is a top-level Content folder that is not ours, so
`.gitignore` and `Tools/check_fab.py` keep it out of git. A new checkout with the pack makes
the copies on its first `Tools/build_nature.sh` run; until then the lodgepole pines render
with the default material.

**Pine impostors baked locally (WILD-23).** Past 55 m the five full-size lodgepole meshes
draw as octahedral impostors: pictures of each mesh from 144 directions, which
`Tools/bake_impostors.sh` renders into `Content/FabImpostors/<mesh>/` (two 2048x2048
textures, a quad mesh and a material instance per mesh). The pictures are made from the
pack, so that folder is a top-level Content folder that is not ours: `.gitignore` and
`Tools/check_fab.py` keep it out of git. Only their parent material,
`/Game/Nature/M_PineImpostor` (our own shader code and engine textures), is committed.
`build_nature.sh` and `build_tetons.sh` run the bake first when a mesh has no impostor yet
(about 30 s per mesh plus the editor start). A checkout with the pack but no bake builds
the far pines as billboards; a map built with impostors needs them baked in that checkout
(run `Tools/bake_impostors.sh` once), or the pines past 55 m and their HLODs do not show.

The Launcher puts packs at the top of `Content/` and keeps its own copy of every
download in `~/Library/Application Support/com.epicgames.eglv2/FabLibrary/`. Unreal
uses only the copy in `Content/`. These folders are git-ignored (see *Keeping Fab
content out of git* in HANDOFF); leave them where they are, since the table names
these paths.

## Still to add

| Kind | What to add | Notes |
|---|---|---|
| engelmann_spruce | A spruce or fir pack with *static* meshes (Nanite, with billboards or imposters) | Until then the spruce-fir stands use the lodgepole meshes (see above). |

The Megascans 3D downloads in the Launcher's FabLibrary folder (Granite Rock, Granite
Cliff, Goldenrods, Snow Embankment and others) are not imported and not needed: the
packs above cover those kinds.
