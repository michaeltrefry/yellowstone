#!/bin/zsh
# Build the World Partition HLODs of a map (WILD-7): the far forest, approximated from the
# nature cells (Tools/streaming.py sets up the layer and grid). Run it after every build of
# the map or its nature, and once in a fresh clone (the HLODs are never committed: they are
# made from Fab meshes, and Tools/check_fab.py rejects them):
#   Tools/build_hlods.sh                  the Tetons map
#   Tools/build_hlods.sh -DeleteHLODs     remove them again
#   HLOD_MAP=/Game/Test/WaterPluginTest Tools/build_hlods.sh
# The builder renders (it bakes the HLOD textures), so it needs a GPU: no -nullrhi.
# Exits 1 with "HLOD build FAILED" unless the commandlet reports success.
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
map=${HLOD_MAP:-/Game/Maps/Tetons}
steps=("$@")
(( $#steps )) || steps=(-SetupHLODs -BuildHLODs)

log=$(mktemp)
trap 'rm -f "$log"' EXIT
set +e
"$editor" "$root/Wilderness.uproject" "$map" -run=WorldPartitionBuilderCommandlet \
    -Builder=WorldPartitionHLODsBuilder "${steps[@]}" -AllowCommandletRendering -SCCProvider=None \
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 | tee "$log" |
    grep -E 'LogWorldPartitionHLODsBuilder: .*####|LogWorldPartitionBuilderCommandlet|LogHLODBuilder: (Warning|Error)|LogInit: Display: (Success|Failure) - |Error: |Critical error|SIGSEGV' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//'
rc=${pipestatus[1]}
set -e
# The editor can crash during shutdown after a good build, so its success line also counts.
if (( rc != 0 )) && ! grep -q 'LogInit: Display: Success - ' "$log"; then
    echo "HLOD build FAILED (editor exit code $rc, no success line)" >&2
    exit 1
fi
