# Dot-source from app scripts. Never changes the machine/user PATH or registry.
$AppRoot = $PSScriptRoot
$MaxPortable = ((Split-Path -Leaf $AppRoot) -eq 'app') -and (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $AppRoot) 'MAX_LAYOUT.json') -PathType Leaf)
$HomeRoot = if ($MaxPortable) { Split-Path -Parent $AppRoot } else { $AppRoot }
$RuntimeRoot = if ($MaxPortable) { Join-Path $HomeRoot 'runtime' } else { $HomeRoot }
$ModelRoot = if ($MaxPortable) { Join-Path $HomeRoot 'models' } else { $HomeRoot }
$ConfigRoot = if ($MaxPortable) { Join-Path $HomeRoot 'config' } else { $HomeRoot }
$DataRoot = Join-Path $HomeRoot 'data'
$LogsRoot = Join-Path $HomeRoot 'logs'
$ReportsRoot = Join-Path $HomeRoot 'reports'
$ProfileRoot = Join-Path $HomeRoot 'profiles'
$DownloadRoot = Join-Path $HomeRoot 'downloads'
$BasaltHome = Join-Path $RuntimeRoot 'Basalt'
$PolyHome = Join-Path $RuntimeRoot 'PolyStrata'
$BasaltModels = if ($MaxPortable) { Join-Path $ModelRoot 'Basalt' } else { Join-Path $ModelRoot 'BasaltModels' }
$PolyModels = if ($MaxPortable) { Join-Path $ModelRoot 'PolyStrata' } else { Join-Path $ModelRoot 'ModelData' }
$UvHome = Join-Path $RuntimeRoot 'uv'
$CublasHome = Join-Path $RuntimeRoot 'cublas'
$LocalOpenCode = Join-Path $RuntimeRoot 'OpenCode\opencode.exe'
function Initialize-MaxLayout {
    foreach ($dir in @($RuntimeRoot,$ModelRoot,$ConfigRoot,$DataRoot,$LogsRoot,$ReportsRoot,$ProfileRoot,$DownloadRoot,$BasaltModels,$PolyModels)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    # Scope these settings to MAX and its children. The user's global environment stays intact.
    $env:UV_CACHE_DIR = Join-Path $RuntimeRoot 'cache\uv'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $RuntimeRoot 'python'
    $env:UV_PYTHON_BIN_DIR = Join-Path $RuntimeRoot 'python-bin'
    $env:UV_PYTHON_INSTALL_BIN = '0'
    $env:UV_TOOL_DIR = Join-Path $RuntimeRoot 'uv-tools'
    $env:UV_TOOL_BIN_DIR = Join-Path $RuntimeRoot 'uv-tool-bin'
    $env:UV_PYTHON_CACHE_DIR = Join-Path $RuntimeRoot 'cache\python'
    $env:UV_MANAGED_PYTHON = '1'
    $env:PIP_CACHE_DIR = Join-Path $RuntimeRoot 'cache\pip'
    $env:HF_HOME = Join-Path $RuntimeRoot 'cache\huggingface'
    $env:HF_HUB_CACHE = Join-Path $env:HF_HOME 'hub'
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONUTF8 = '1'
    if (Test-Path -LiteralPath $CublasHome -PathType Container) { $env:PATH = "$CublasHome;$env:PATH" }
}
function Write-MaxText([string]$Path,[string]$Value) {
    $tmp = "$Path.$([Guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllText($tmp,$Value,([Text.UTF8Encoding]::new($false)))
        for($i=0;$i -lt 8;$i++){try{if ([IO.File]::Exists($Path)) { [IO.File]::Replace($tmp,$Path,$null) } else { [IO.File]::Move($tmp,$Path) };break}catch [IO.IOException]{if($i -eq 7){throw};Start-Sleep -Milliseconds (30*($i+1))}}
    } finally { if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force } }
}
function Write-MaxJson([string]$Path,$Value) { Write-MaxText $Path ($Value | ConvertTo-Json -Depth 12) }
function Get-MaxJson([string]$Path) { if (Test-Path -LiteralPath $Path -PathType Leaf) { try { return Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json } catch { return $null } }; return $null }
function Enter-MaxOperation {
    $path = Join-Path $ConfigRoot 'operation.lock'
    try { return [IO.File]::Open($path,[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None) }
    catch { throw 'Another MAX installation/start/calibration is running. Finish or close that task first.' }
}
function Get-MaxPython {
    foreach ($p in @((Join-Path $BasaltHome '.venv\Scripts\python.exe'),(Join-Path $PolyHome 'terminal\.venv\Scripts\python.exe'),(Join-Path $RuntimeRoot 'max-python\Scripts\python.exe'))) {
        if (Test-Path -LiteralPath $p -PathType Leaf) { return $p }
    }
    if ($MaxPortable -and (Split-Path -Leaf $HomeRoot) -eq 'max-ultra') {
        $repo=Split-Path -Parent $HomeRoot
        $p=Join-Path $repo '.venv\Scripts\python.exe'
        if ((Test-Path -LiteralPath (Join-Path $repo 'CMakeLists.txt') -PathType Leaf) -and (Test-Path -LiteralPath $p -PathType Leaf)) { return $p }
    }
    return $null
}
