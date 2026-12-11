#!/bin/zsh
# The in-game map (WILD-19): make the picture and its data from SourceData/generated
# (Tools/make_map_image.py), then import them as /Game/Terrain/T_TetonMap and DA_TetonMap
# (Tools/import_map.py). No map changes; the game loads DA_TetonMap by path. About 20 s.
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
python=python3
[[ -x $root/Tools/.venv/bin/python ]] && python=$root/Tools/.venv/bin/python
"$python" -I "$root/Tools/make_map_image.py"
# Judge the run by the "Wilderness map: built" line; the editor's exit code is unreliable.
log=$(mktemp)
trap 'rm -f "$log"' EXIT
"$editor" "$root/Wilderness.uproject" /Game/Maps/Wilderness "-ExecutePythonScript=$root/Tools/import_map.py" \
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    grep -E 'LogPython: Error|Wilderness map: |Traceback|Error: |^\s+File ' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//' | tee "$log" || true
grep -q "Wilderness map: built" "$log" || { echo "map import FAILED" >&2; exit 1; }
