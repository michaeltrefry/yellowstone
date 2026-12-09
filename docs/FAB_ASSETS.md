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

## In use (free packs, added from the Epic Games Launcher)

| Pack | Folder | Used for |
|---|---|---|
| Birch Tree Sample (FC) | `Content/FC_BirchTreeSample` | aspen: birch trees 01–08 (white bark, stands in for aspen); aspen_young: saplings and seedling; grass: two grass clumps and clover |
| Megaplant Library, Himalayan Cedar | `Content/Megaplant_Library` | lodgepole_pine (cedar A–D) and engelmann_spruce (cedar E–H) up close. Nanite skeletal meshes. A cedar is broader than a lodgepole; WILD-6 may scale it narrower |
| Pine Imposter Pack | `Content/Pine_Imposter_Pack` | distant conifers: imposters 1–5 for lodgepole, 6–10 for spruce (flat cards, only for far away) |

These folders sit at the top of `Content/` because the Launcher put them there. They
are git-ignored (see *Keeping Fab content out of git* in HANDOFF); leave them where
they are, since the table names these paths.

## Still to add (all free Megascans, from the Fab window in the editor)

Open the editor, Window → Fab, search each name, then Add to project. After the
import, put the asset's path in the kind's `near` list in `Tools/nature_assets.json`.

| Kind | Fab listing to add | Notes |
|---|---|---|
| wildflowers | Goldenrods | Yellow late-summer flowers in the meadows |
| sagebrush | Megaplants Greasewood | No free sagebrush model found; greasewood is the closest grey-green desert shrub |
| boulders | Granite Rock | Teton peaks are granite and gneiss |
| scree | Granite Rock (the small pieces), Tundra Rocky Ground | Loose rock on steep slopes below cliffs |
| cliff_rock | Granite Cliff, Massive Tundra Rock Formation | Large rock faces on the peaks |
| terrain_grass | Tundra Grass | Ground surface for meadows and flats |
| terrain_dirt | Stony Soil, Rocky Forest Floor | Forest floor and bare ground |
| terrain_rock | Tundra Rocky Ground | Rock surface on steep slopes |
| terrain_snow | Snow Embankment | Snowfields on the peaks |

Optional: Dried Grass and Grass Clumps (more grass variety on the sagebrush flats),
and Megaplants Norway Spruce (closer to Engelmann spruce than the cedar; put it in
`engelmann_spruce`).

The listing names come from a Fab search on 2026-12-08. If one is gone, any
free Megascans asset of the same kind works: only its path goes in the table.
