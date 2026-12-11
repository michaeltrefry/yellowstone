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

$python = Join-Path $root 'Tools\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
# The distant terrain's mesh around the map (WILD-18), from the committed height grids and
# land cover, and the ground cover past the edge (WILD-24).
& $python "$root\Tools\distant_mesh.py"
if ($LASTEXITCODE -ne 0) { throw "distant_mesh.py failed" }
# Forests and rocks: where each one goes is computed first, in plain Python (numpy, Pillow);
# past the edge they stand on the distant mesh, so this comes after it.
& $python "$root\Tools\nature_placement.py"
if ($LASTEXITCODE -ne 0) { throw "nature_placement.py failed" }
# The ground maps for the terrain material and its grass (WILD-5). The snow textures come
# from the Epic Games Launcher's Fab download, which ground_cover.py finds on a Mac only.
& $python "$root\Tools\ground_cover.py" --snow
if ($LASTEXITCODE -ne 0) { throw "ground_cover.py failed" }

# The pines' impostors (WILD-23, Tools/bake_impostors.py; same as bake_impostors.sh), if not
# baked yet; without them the far pines stay billboards. Set NATURE_IMPOSTORS=0 to skip.
# It runs from -ExecCmds (scene captures of Nanite meshes need the editor to tick), so the
# editor quits only from inside the script: a watchdog stops it after IMPOSTOR_TIMEOUT_S.
if ($env:NATURE_IMPOSTORS -ne '0') {
    $bakeLog = [System.IO.Path]::GetTempFileName()
    $limit = if ($env:IMPOSTOR_TIMEOUT_S) { [int]$env:IMPOSTOR_TIMEOUT_S } else { 2400 }
    $bake = Start-Process -FilePath $editor -PassThru -NoNewWindow -RedirectStandardOutput $bakeLog `
        -ArgumentList @("`"$root\Wilderness.uproject`"", '/Game/Maps/Wilderness',
            "`"-ExecCmds=py $root\Tools\bake_impostors.py`"",
            '-unattended', '-nosplash', '-stdout', '-FullStdOutLogOutput')
    $timedOut = -not $bake.WaitForExit($limit * 1000)
    if ($timedOut) {
        Write-Host "impostor bake: the editor still runs after $limit s; stopping it"
        Stop-Process -Id $bake.Id -Force -ErrorAction SilentlyContinue
    }
    $bakeLines = Get-Content $bakeLog
    $bakeLines | Select-String -Pattern 'LogPython: Error|Wilderness impostors: |Traceback|Error: ' |
        ForEach-Object { $_.Line -replace '^\[[^\]]+\]\[[^\]]+\]', '' }
    if ($timedOut -or -not ($bakeLines -match 'Wilderness impostors: done')) {
        Write-Host "impostor bake failed; far pines stay billboards"
    }
    Remove-Item $bakeLog -ErrorAction SilentlyContinue
}

$built = $false
& $editor "$root\Wilderness.uproject" /Game/Maps/Wilderness "-ExecutePythonScript=$root\Tools\build_tetons.py" `
    -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
    Select-String -Pattern 'LogPython: Error|Wilderness: |Wilderness nature: |Wilderness ground: |Wilderness streaming: |Wilderness distant: |LogWildernessBuild|Traceback|Error: ' |
    ForEach-Object {
        $line = $_.Line -replace '^\[[^\]]+\]\[[^\]]+\]', ''
        if ($line -match 'Wilderness: built /Game/Maps/Tetons') { $built = $true }
        $line
    }

# The far forest's HLODs: built locally from the Fab meshes, never committed (WILD-7).
# The builder renders (it bakes the HLOD textures), so no -nullrhi.
if ($built) {
    $hlodOk = $false
    & $editor "$root\Wilderness.uproject" /Game/Maps/Tetons -run=WorldPartitionBuilderCommandlet `
        -Builder=WorldPartitionHLODsBuilder -SetupHLODs -BuildHLODs -AllowCommandletRendering -SCCProvider=None `
        -unattended -nosplash -stdout -FullStdOutLogOutput 2>&1 |
        Select-String -Pattern 'LogWorldPartitionHLODsBuilder: .*####|LogHLODBuilder: (Warning|Error)|LogWorldPartitionBuilderCommandlet|LogInit: Display: (Success|Failure) - |Error: |Fatal' |
        ForEach-Object {
            $line = $_.Line -replace '^\[[^\]]+\]\[[^\]]+\]', ''
            if ($line -match 'LogInit: Display: Success - ') { $hlodOk = $true }
            $line
        }
    # The editor can crash during shutdown after a good build, so its success line also counts.
    if ($LASTEXITCODE -ne 0 -and -not $hlodOk) {
        Write-Host "HLOD build FAILED (editor exit code $LASTEXITCODE, no success line)"
        exit 1
    }
}
