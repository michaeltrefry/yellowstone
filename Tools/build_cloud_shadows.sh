#!/bin/zsh
# Rebuild the cloud-shadow materials (WILD-16): /Game/Terrain/M_CloudShadowMap and
# M_CloudShadowLight, made by Tools/build_cloud_shadows.py. No map changes; the game finds them
# by path (UWildernessCloudShadows). About 1 min.
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
# Judge the run by the "Wilderness cloud shadows: built" line; the editor's exit code is unreliable.
log=$(mktemp)
trap 'rm -f "$log"' EXIT
"$editor" "$root/Wilderness.uproject" /Game/Maps/Wilderness "-ExecutePythonScript=$root/Tools/build_cloud_shadows.py" \
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    grep -E 'LogPython: Error|Wilderness cloud shadows: |Traceback|Error: |^\s+File |LogShaderCompilers: (Error|Warning)|\[SM[56]\]|error:' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//' | tee "$log" || true
grep -q "Wilderness cloud shadows: built" "$log" || { echo "cloud shadow build FAILED" >&2; exit 1; }
