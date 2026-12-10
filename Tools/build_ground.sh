#!/bin/zsh
# Rebuild only the ground of a saved map (WILD-5): its textured terrain material and the
# landscape grass (grass, wildflowers, sagebrush), keeping everything else:
#   Tools/build_ground.sh                                  the Tetons map
#   GROUND_MAP=/Game/Test/WaterPluginTest Tools/build_ground.sh  the 1/8-scale test map
# Runs Tools/ground_cover.py (python3 with numpy and Pillow), then Tools/build_ground.py in
# an unattended editor started on the small Wilderness map. Rendering stays on (the map
# holds a landscape; see the -nullrhi trap in docs/HANDOFF.md).
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
python=python3
[[ -x $root/Tools/.venv/bin/python ]] && python=$root/Tools/.venv/bin/python
export GROUND_MAP=${GROUND_MAP:-/Game/Maps/Tetons}

"$python" "$root/Tools/ground_cover.py" --snow
# Judge the run by the "Wilderness ground: saved" line; the editor's exit code is unreliable.
log=$(mktemp)
trap 'rm -f "$log"' EXIT
"$editor" "$root/Wilderness.uproject" /Game/Maps/Wilderness "-ExecutePythonScript=$root/Tools/build_ground.py" \
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    grep -E 'LogPython: Error|Wilderness (ground|nature): |LogWildernessBuild|Traceback|Error: |^\s+File |LogShaderCompilers: (Error|Warning)|\[SM[56]\]|error:' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//' | tee "$log" || true
grep -q "Wilderness ground: saved $GROUND_MAP" "$log" || { echo "ground build FAILED" >&2; exit 1; }
