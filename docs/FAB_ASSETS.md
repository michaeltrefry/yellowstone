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
| Granite Formations Environment Kit, paid | `Content/GraniteFormations` | cliff_rock (20 large rocks), boulders (30 medium), scree (40 small); terrain_grass, terrain_dirt, terrain_rock (steppe grass, dry soil and rock texture sets); grass (5 clumps) |
| Megaplant Library: Greasewood | `Content/Megaplant_Library/Shrub_Greasewood` | sagebrush (greasewood A–D; no free sagebrush model found, greasewood is the closest grey-green shrub) |
| Birch Tree Sample (FC) | `Content/FC_BirchTreeSample` | aspen (birch 01–08, white bark), aspen_young (saplings), grass (2 clumps and clover) |
| Light Foliage | `Content/Light_Foliage` | grass (8 clumps), wildflowers (1) |
| Temperate Vegetation: Meadow Flowers | `Content/PN_MeadowFlowers` | wildflowers (first variant of each of 20 flowers) |

Also added but not in the table yet: Temperate Vegetation: Optimized Grass Library
(`Content/PN_GrassLibrary`, 110 grass meshes), Megaplant Library: Himalayan Cedar
(`Content/Megaplant_Library/Tree_Himalayan_Cedar`), Pine Tree Pack (Imposter)
(`Content/Pine_Imposter_Pack`), and the animal packs (wildlife, WILD-F2).

**Why engelmann_spruce uses the lodgepole meshes (WILD-6).** The Himalayan cedars are Nanite
*skeletal* meshes. They render as instanced skinned meshes (`UInstancedSkinnedMeshComponent`),
but every instance costs game-thread and render-thread time each frame whether it is on
screen or not: 532,000 spruce took about 35 ms of game thread and 20–25 ms of render thread
a frame (CSV profile at sagebrush_flats), with no animation playing and with 16x fewer
components. That is about 70 ns per instance, so a spruce-fir forest of them cannot reach
60 fps. The spruce-fir stands therefore use the lodgepole pine meshes (the taller variants,
scaled 1.0–1.45) and their billboards. The greasewood (sagebrush) meshes are skeletal too:
WILD-5 should expect the same per-instance cost.

**Materials made instanceable locally.** The Pinus_Contorta materials were saved without the
"used with instanced static meshes" flag, so instanced they render the default material.
`Tools/build_nature.py` copies each such material into `Content/FabUsageFixes/` (same
sub-path), sets the flag on the copy and points the instanced components at it. The pack
itself is never modified; `FabUsageFixes` is a top-level Content folder that is not ours, so
`.gitignore` and `Tools/check_fab.py` keep it out of git. A new checkout with the pack makes
the copies on its first `Tools/build_nature.sh` run; until then the lodgepole pines render
with the default material.

The Launcher puts packs at the top of `Content/` and keeps its own copy of every
download in `~/Library/Application Support/com.epicgames.eglv2/FabLibrary/`. Unreal
uses only the copy in `Content/`. These folders are git-ignored (see *Keeping Fab
content out of git* in HANDOFF); leave them where they are, since the table names
these paths.

## Still to add

| Kind | What to add | Notes |
|---|---|---|
| terrain_snow | A free Megascans snow surface, as a texture set (2K) | None of the packs has a tileable snow texture. Until then the terrain keeps its plain white snow. |
| engelmann_spruce | A spruce or fir pack with *static* meshes (Nanite, with billboards or imposters) | Until then the spruce-fir stands use the lodgepole meshes (see above). |

The Megascans 3D downloads in the Launcher's FabLibrary folder (Granite Rock, Granite
Cliff, Goldenrods, Snow Embankment and others) are not imported and not needed: the
packs above cover those kinds.
