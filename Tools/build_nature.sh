#!/bin/zsh
# Rebuild only the forests and rocks (WILD-6) of a map, keeping its terrain, sky and lakes, and
# set up its streaming (Tools/streaming.py); then rebuild the HLODs with Tools/build_hlods.sh:
#   Tools/build_nature.sh                        the Tetons map
#   NATURE_MAP=/Game/Test/WaterPluginTest Tools/build_nature.sh   the 1/8-scale test map
#   NATURE_REGION=xmin,xmax,ymin,ymax (cm)       only that part of the map (quick tests)
#   NATURE_KINDS=lodgepole_pine,boulders          only those kinds (quick tests)
# Runs Tools/nature_placement.py (python3 with numpy and Pillow), then Tools/build_nature.py
# in an unattended editor started on the small Wilderness map (build_nature.py loads the meshes,
# then the map). Rendering stays on (the map holds a landscape;
# see the -nullrhi trap in docs/HANDOFF.md).
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
python=python3
[[ -x $root/Tools/.venv/bin/python ]] && python=$root/Tools/.venv/bin/python
export NATURE_MAP=${NATURE_MAP:-/Game/Maps/Tetons}

"$python" "$root/Tools/nature_placement.py"
# Judge the run by the "Wilderness nature: saved" line; the editor's exit code is unreliable.
"$editor" "$root/Wilderness.uproject" /Game/Maps/Wilderness "-ExecutePythonScript=$root/Tools/build_nature.py" \
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    grep -E 'LogPython: Error|Wilderness (nature|streaming): |LogWildernessBuild|Traceback|Error: |^\s+File ' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//' || true
