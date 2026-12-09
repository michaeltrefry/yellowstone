#!/bin/zsh
# Build the World Partition HLODs of a map (WILD-7): the far forest, approximated from the
# nature cells (Tools/streaming.py sets up the layer and grid). Run it after every build of
# the map or its nature, and once in a fresh clone (the HLODs are never committed: they are
# made from Fab meshes, and Tools/check_fab.py rejects them):
#   Tools/build_hlods.sh                  the Tetons map
#   Tools/build_hlods.sh -DeleteHLODs     remove them again
#   MAP=/Game/Test/WaterPluginTest Tools/build_hlods.sh
# The builder renders (it bakes the HLOD textures), so it needs a GPU: no -nullrhi.
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
map=${MAP:-/Game/Maps/Tetons}
steps=("$@")
(( $#steps )) || steps=(-SetupHLODs -BuildHLODs)

# Judge the run by the builder's own lines; the editor's exit code is unreliable.
"$editor" "$root/Wilderness.uproject" "$map" -run=WorldPartitionBuilderCommandlet \
    -Builder=WorldPartitionHLODsBuilder "${steps[@]}" -AllowCommandletRendering -SCCProvider=None \
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    grep -E 'LogWorldPartitionHLODsBuilder: .*####|LogWorldPartitionBuilderCommandlet|LogHLODBuilder: (Warning|Error)|Error: |Critical error|SIGSEGV' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//' || true
