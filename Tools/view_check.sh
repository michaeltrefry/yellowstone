#!/bin/zsh
# Take a photo and measure the frame rate at each fixed test view (Tools/test_views.py).
#   Tools/view_check.sh              all five views
#   Tools/view_check.sh alpine_lake  one view by name
# Renders the game off-screen at exactly 1920x1080 (a window that size does not fit a
# MacBook screen, so Unreal would shrink it) with vsync and the frame cap off, waits WARMUP seconds,
# averages the frame rate over MEASURE seconds, then takes the photo. Close other
# Unreal processes first: they share the GPU and lower the numbers.
# Results: a table on stdout and in Saved/ViewCheck/<time>.txt; photos in ~/Pictures/Wilderness.
set -e
root=${0:A:h:h}
engine=${UE_ROOT:-"/Users/Shared/Epic Games/UE_5.8"}
editor="$engine/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
[[ -x $editor ]] || { echo "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder" >&2; exit 1; }
python=python3
[[ -x $root/Tools/.venv/bin/python ]] && python=$root/Tools/.venv/bin/python
warmup=${WARMUP:-15}
measure=${MEASURE:-10}

mkdir -p "$root/Saved/ViewCheck"
report="$root/Saved/ViewCheck/$(date +%Y%m%d_%H%M%S).txt"
log=$(mktemp -t view_check)
printf "%-18s %8s %8s %9s  %s\n" view avg_fps 1%_low worst_ms photo | tee "$report"
"$python" "$root/Tools/test_views.py" | while read -r name view; do
    [[ -n $1 && $1 != $name ]] && continue
    "$editor" "$root/Wilderness.uproject" /Game/Maps/Tetons -game -RenderOffscreen -ResX=1920 -ResY=1080 \
        "-ViewFrom=$view" -AutoPhoto "-AutoPhotoDelay=$warmup" "-MeasureFps=$measure" \
        '-ExecCmds=r.SetRes 1920x1080w,r.VSync 0,t.MaxFPS 0' -unattended -stdout > "$log" 2>&1 || true
    fps=$(grep -o 'Wilderness fps: .*' "$log" | tail -1)
    photo=$(grep -o 'Wilderness photo: [^ ]*' "$log" | tail -1 | cut -d' ' -f3)
    if [[ -z $fps ]]; then
        cp "$log" "$report.$name.log"
        printf "%-18s %8s %8s %9s  %s\n" "$name" - - - "no fps line (log: $report.$name.log)" | tee -a "$report"
        continue
    fi
    avg=$(sed -E 's/.*average ([0-9.]+).*/\1/' <<< "$fps")
    low=$(sed -E 's/.*1% low ([0-9.]+).*/\1/' <<< "$fps")
    worst=$(sed -E 's/.*worst frame ([0-9.]+) ms.*/\1/' <<< "$fps")
    printf "%-18s %8s %8s %9s  %s\n" "$name" "$avg" "$low" "$worst" "$photo" | tee -a "$report"
done
rm -f "$log"
echo "report: $report"
