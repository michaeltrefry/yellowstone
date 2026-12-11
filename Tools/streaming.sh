#!/bin/zsh
# Turn World Partition streaming on in a built map and set up its grid and HLOD layer
# (Tools/streaming.py), without rebuilding it:
#   Tools/streaming.sh                                 the Tetons map
#   NATURE_MAP=/Game/Test/WaterPluginTest Tools/streaming.sh
# Then build the HLODs with Tools/build_hlods.sh. Rendering stays on (the map holds a
# landscape; see the -nullrhi trap in docs/HANDOFF.md).
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
export NATURE_MAP=${NATURE_MAP:-/Game/Maps/Tetons}
# Judge the run by the "Wilderness streaming: saved" line; the editor's exit code is unreliable.
log=$(mktemp)
trap 'rm -f "$log"' EXIT
"$editor" "$root/Wilderness.uproject" /Game/Maps/Wilderness "-ExecutePythonScript=$root/Tools/streaming.py" \
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    grep -E 'LogPython: Error|Wilderness (streaming|nature): |LogWildernessBuild|Traceback|Error: |^\s+File ' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//' | tee "$log" || true
grep -q "Wilderness streaming: saved $NATURE_MAP" "$log" || { echo "streaming setup FAILED" >&2; exit 1; }
