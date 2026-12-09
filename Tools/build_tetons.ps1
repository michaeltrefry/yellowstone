# Rebuild the Tetons map from SourceData/generated (run prepare_terrain.py first).
# Clears the previous map, then runs build_tetons.py in an unattended editor that
# starts on the small Wilderness map so Tetons is never loaded while deleted.
# Rendering stays ON: landscape edit layers are merged on the GPU, and with
# -nullrhi the merge never happens and the terrain saves flat.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

# Locate UE 5.8: launcher installs register per-user (HKCU) or machine-wide (HKLM).
$engineDir = $env:UE_ROOT
if (-not $engineDir) {
    $engineDir = (Get-ItemProperty 'HKCU:\Software\Epic Games\Unreal Engine\Builds' -ErrorAction SilentlyContinue).'5.8'
}
if (-not $engineDir) {
    $engineDir = (Get-ItemProperty 'HKLM:\SOFTWARE\EpicGames\Unreal Engine\5.8' -ErrorAction SilentlyContinue).InstalledDirectory
}
$editor = Join-Path $engineDir 'Engine\Binaries\Win64\UnrealEditor-Cmd.exe'
if (-not $engineDir -or -not (Test-Path $editor)) {
    throw "Unreal Engine 5.8 not found; set UE_ROOT to the engine install folder"
}

foreach ($p in @(
        "$root\Content\Maps\Tetons.umap",
        "$root\Content\__ExternalActors__\Maps\Tetons",
        "$root\Content\__ExternalObjects__\Maps\Tetons",
        "$root\Content\Water\Lakes")) {
    if (Test-Path $p) { Remove-Item -Recurse -Force $p }
}

# Forests and rocks: where each one goes is computed first, in plain Python (numpy, Pillow).
$python = Join-Path $root 'Tools\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
& $python "$root\Tools\nature_placement.py"
if ($LASTEXITCODE -ne 0) { throw "nature_placement.py failed" }

& $editor "$root\Wilderness.uproject" /Game/Maps/Wilderness "-ExecutePythonScript=$root\Tools\build_tetons.py" `
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    Select-String -Pattern 'LogPython: Error|Wilderness: |Wilderness nature: |LogWildernessBuild|Traceback|Error: ' |
    ForEach-Object { $_.Line -replace '^\[[^\]]+\]\[[^\]]+\]', '' }
