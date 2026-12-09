#!/bin/zsh
# Check the forests and rocks (WILD-6) of a saved map: instance counts per kind, the
# collision test, and the count of instances inside lake outlines (must be 0).
#   Tools/check_nature.sh                 the Tetons map
#   NATURE_MAP=/Game/Test/WaterPluginTest Tools/check_nature.sh
# Read-only: runs Tools/check_nature.py in an editor without rendering (it saves nothing and
# makes no material copies), then the lake count in python3 (numpy). Exits non-zero if a
# kind whose meshes this checkout has has no instances, or if either check fails.
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
python=python3
[[ -x $root/Tools/.venv/bin/python ]] && python=$root/Tools/.venv/bin/python
map=${NATURE_MAP:-/Game/Maps/Tetons}

rm -f "$root/Saved/Nature/check_instances.bin"
out=$("$editor" "$root/Wilderness.uproject" "$map" "-ExecutePythonScript=$root/Tools/check_nature.py" \
    -unattended -nullrhi -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    grep -E 'LogPython: Error|Wilderness check: |Wilderness nature: [a-z_]+: |Traceback|^\s+File ' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//' || true)
print -r -- "$out"
[[ -f $root/Saved/Nature/check_instances.bin ]] || { echo "check_nature.py wrote no instance dump" >&2; exit 1; }
"$python" "$root/Tools/nature_placement.py" --check-lakes
grep -q "collision test passed" <<< "$out" || { echo "collision test failed" >&2; exit 1; }
