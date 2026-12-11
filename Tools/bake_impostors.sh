#!/bin/zsh
# Bake the pines' octahedral impostors (WILD-23, Tools/bake_impostors.py) into
# Content/FabImpostors (made from Fab meshes: git-ignored, never committed):
#   Tools/bake_impostors.sh                     meshes without impostors yet
#   IMPOSTOR_REBAKE=1 Tools/bake_impostors.sh   all of them again
#   IMPOSTOR_MESHES=SM_Pinus_contorta_G_HD Tools/bake_impostors.sh   only those (rebaked)
#   IMPOSTOR_DEBUG=1 ...                         also writes the captures to Saved/Impostors
#   IMPOSTOR_TIMEOUT_S=600 ...                   stop the editor after that many seconds (default 2400)
# Tools/build_nature.sh runs it first. About 30 s per mesh plus the editor start; needs a GPU.
# The script runs from -ExecCmds (not -ExecutePythonScript): scene captures of Nanite meshes
# need the editor to tick. Judge the run by the "Wilderness impostors: done" line. An
# unattended editor that never quits would hang the build scripts, so a watchdog stops it
# after IMPOSTOR_TIMEOUT_S (a full bake of the five meshes took 76 s with the shaders already
# compiled; the first run compiles them) and the run fails.
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }

log=$(mktemp)
trap 'rm -f "$log"' EXIT
limit=${IMPOSTOR_TIMEOUT_S:-2400}
"$editor" "$root/Wilderness.uproject" /Game/Maps/Wilderness "-ExecCmds=py $root/Tools/bake_impostors.py" \
    -unattended -nosplash -stdout -FullStdOutLogOutput > "$log" 2>&1 &
pid=$!
waited=0 timed_out=0
while kill -0 $pid 2>/dev/null; do
    if (( waited >= limit )); then
        timed_out=1
        echo "impostor bake: the editor still runs after $limit s; stopping it" >&2
        kill $pid 2>/dev/null || true
        sleep 10
        kill -9 $pid 2>/dev/null || true
        break
    fi
    sleep 2
    (( waited += 2 ))
done
wait $pid 2>/dev/null || true
grep -E 'LogPython: Error|Wilderness impostors: |Traceback|Error: |^\s+File ' "$log" | sed -E 's/^\[[^]]+\]\[[^]]+\]//' || true
(( ! timed_out )) && grep -q 'Wilderness impostors: done' "$log" || { echo "impostor bake FAILED" >&2; exit 1; }
