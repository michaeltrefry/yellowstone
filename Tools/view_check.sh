#!/bin/zsh
# Take a photo and measure the frame rate at each fixed test view (Tools/test_views.py).
#   Tools/view_check.sh              all five views
#   Tools/view_check.sh alpine_lake  one view by name
# Renders the game off-screen at exactly 1920x1080 (a window that size does not fit a
# MacBook screen, so Unreal would shrink it) with vsync and the frame cap off, waits WARMUP seconds,
# averages the frame rate over MEASURE seconds, then takes the photo. Close other
# Unreal processes first: they share the GPU and lower the numbers.
# Results: a table on stdout and in Saved/ViewCheck/<time>.txt, each view's game log
# beside it; photos in ~/Pictures/Wilderness. Exits non-zero if any view gave no fps or
# no photo, or if the view name is unknown.
# Environment: WARMUP (s, default 15), MEASURE (s, default 10), and EXTRA_CMDS, console
# commands appended to the run's -ExecCmds list to A/B a setting without editing config,
# e.g. EXTRA_CMDS='r.ScreenPercentage 75,r.Lumen.Reflections.Allow 0' Tools/view_check.sh
set -e -o pipefail
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
python=python3
[[ -x $root/Tools/.venv/bin/python ]] && python=$root/Tools/.venv/bin/python
warmup=${WARMUP:-15}
measure=${MEASURE:-10}
cmds='r.SetRes 1920x1080w,r.VSync 0,t.MaxFPS 0'
[[ -n $EXTRA_CMDS ]] && cmds="$cmds,$EXTRA_CMDS"

mkdir -p "$root/Saved/ViewCheck"
report="$root/Saved/ViewCheck/$(date +%Y%m%d_%H%M%S).txt"
views=$("$python" "$root/Tools/test_views.py")
if [[ -n $1 ]] && ! grep -q "^$1 " <<< "$views"; then
    echo "unknown view '$1'; views are: $(cut -d' ' -f1 <<< "$views" | tr '\n' ' ')" >&2
    exit 2
fi
pgrep -q UnrealEditor && echo "warning: another Unreal process is running; it lowers the numbers" >&2
failed=0
[[ -n $EXTRA_CMDS ]] && echo "extra commands: $EXTRA_CMDS" | tee "$report"
printf "%-18s %8s %8s %9s  %s\n" view avg_fps 1%_low worst_ms photo | tee -a "$report"
while read -r name view; do
    [[ -n $1 && $1 != $name ]] && continue
    log="$report.$name.log"
    "$editor" "$root/Wilderness.uproject" /Game/Maps/Tetons -game -RenderOffscreen -ResX=1920 -ResY=1080 \
        "-ViewFrom=$view" -AutoPhoto "-AutoPhotoDelay=$warmup" "-MeasureFps=$measure" \
        "-ExecCmds=$cmds" -unattended -stdout > "$log" 2>&1 || true
    fps=$(grep -o 'Wilderness fps: .*' "$log" | tail -1)
    photo=$(grep -o 'Wilderness photo: [^ ]*' "$log" | tail -1 | cut -d' ' -f3)
    if [[ -z $fps || -z $photo || ! -f $photo ]]; then
        failed=1
        printf "%-18s %8s %8s %9s  %s\n" "$name" - - - "no fps line or no photo (log: $log)" | tee -a "$report"
        continue
    fi
    avg=$(sed -E 's/.*average ([0-9.]+).*/\1/' <<< "$fps")
    low=$(sed -E 's/.*1% low ([0-9.]+).*/\1/' <<< "$fps")
    worst=$(sed -E 's/.*worst frame ([0-9.]+) ms.*/\1/' <<< "$fps")
    printf "%-18s %8s %8s %9s  %s\n" "$name" "$avg" "$low" "$worst" "$photo" | tee -a "$report"
done <<< "$views"
echo "report: $report"
exit $failed
