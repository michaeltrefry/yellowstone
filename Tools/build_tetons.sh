#!/bin/zsh
# Rebuild the Tetons map from SourceData/generated (run prepare_terrain.py first).
# Mac counterpart of build_tetons.ps1: clears the previous map, then runs
# build_tetons.py in an unattended editor that starts on the small Wilderness map
# so Tetons is never loaded while deleted. Rendering stays ON: landscape edit
# layers are merged on the GPU, and with -nullrhi the terrain saves flat.
set -e
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }

python=python3
[[ -x $root/Tools/.venv/bin/python ]] && python=$root/Tools/.venv/bin/python
# The distant terrain's mesh around the map (WILD-18), from the committed height grids and
# land cover, and the ground cover past the edge (WILD-24).
"$python" "$root/Tools/distant_mesh.py"
# Forests and rocks: where each one goes is computed first, in plain Python (numpy, Pillow);
# past the edge they stand on the distant mesh, so this comes after it.
"$python" "$root/Tools/nature_placement.py"
# The ground maps for the terrain material and its grass (WILD-5), and the snow textures
# from the Launcher's Fab download if this machine has it.
"$python" "$root/Tools/ground_cover.py" --snow
# The pines' impostors (WILD-23), if not baked yet; without them the far pines stay billboards.
[[ ${NATURE_IMPOSTORS:-1} == 0 ]] || "$root/Tools/bake_impostors.sh" || echo "impostor bake failed; far pines stay billboards" >&2

rm -rf "$root/Content/Maps/Tetons.umap" \
    "$root/Content/__ExternalActors__/Maps/Tetons" \
    "$root/Content/__ExternalObjects__/Maps/Tetons" \
    "$root/Content/Water/Lakes"

# The editor's exit code is unreliable (it can crash during shutdown after a good
# save): judge the build by the "Wilderness: built /Game/Maps/Tetons" line.
log=$(mktemp)
trap 'rm -f "$log"' EXIT
"$editor" "$root/Wilderness.uproject" /Game/Maps/Wilderness "-ExecutePythonScript=$root/Tools/build_tetons.py" \
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    grep -E 'LogPython: Error|Wilderness: |Wilderness nature: |Wilderness ground: |Wilderness streaming: |Wilderness distant: |LogWildernessBuild|Traceback|Error: ' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//' | tee "$log" || true

# The far forest's HLODs: built locally from the Fab meshes, never committed (WILD-7).
grep -q "Wilderness: built /Game/Maps/Tetons" "$log" || { echo "map build FAILED" >&2; exit 1; }
"$root/Tools/build_hlods.sh" || { echo "HLOD build FAILED" >&2; exit 1; }
