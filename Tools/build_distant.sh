#!/bin/zsh
# Add or update the distant terrain and the map-edge walls in a saved map (WILD-18),
# keeping everything else:
#   Tools/build_distant.sh                                    the Tetons map
#   DISTANT_MAP=/Game/Test/WaterPluginTest Tools/build_distant.sh
# Runs Tools/distant_mesh.py (python3 with numpy and Pillow), then Tools/build_distant.py in
# an unattended editor started on the small Wilderness map. Rendering stays on (the map
# holds a landscape; see the -nullrhi trap in docs/HANDOFF.md). About 1 min. The trees past
# the edge stand on the mesh: after changing it, rebuild them too (Tools/build_nature.sh).
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
python=python3
[[ -x $root/Tools/.venv/bin/python ]] && python=$root/Tools/.venv/bin/python
export DISTANT_MAP=${DISTANT_MAP:-/Game/Maps/Tetons}

"$python" "$root/Tools/distant_mesh.py"
# Judge the run by the "Wilderness distant: saved" line; the editor's exit code is unreliable.
log=$(mktemp)
trap 'rm -f "$log"' EXIT
"$editor" "$root/Wilderness.uproject" /Game/Maps/Wilderness "-ExecutePythonScript=$root/Tools/build_distant.py" \
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    grep -E 'LogPython: Error|Wilderness (distant|nature): |LogWildernessBuild|Traceback|Error: |^\s+File |LogShaderCompilers: (Error|Warning)|\[SM[56]\]|error:' |
    sed -E 's/^\[[^]]+\]\[[^]]+\]//' | tee "$log" || true
grep -q "Wilderness distant: saved $DISTANT_MAP" "$log" || { echo "distant terrain build FAILED" >&2; exit 1; }
# Distant terrain is our own (public-domain USGS) data, but check that no absolute path of
# this machine went into the saved assets.
for f in "$root/Content/Terrain/SM_DistantTerrain.uasset" "$root/Content/Terrain/M_DistantTerrain.uasset"; do
    if grep -q "/Users/" "$f"; then echo "$f holds an absolute /Users/ path" >&2; exit 1; fi
done
