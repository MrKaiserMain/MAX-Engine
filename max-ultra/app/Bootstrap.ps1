# Requires Layout.ps1 and Initialize-MaxLayout. All executable archives have fixed SHA-256 pins.
$BootstrapManifest = Get-Content -LiteralPath (Join-Path $AppRoot 'bootstrap_manifest.json') -Raw | ConvertFrom-Json
function Assert-MaxExit([string]$Message) { if ($LASTEXITCODE -ne 0) { throw "$Message (exit $LASTEXITCODE)" } }
function Assert-MaxPlatform {
    if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -notin @('AMD64','amd64')) { throw 'MAX 5.5 requires native Windows x64 PowerShell.' }
    $build=[Environment]::OSVersion.Version.Build;try{$build=[int](Get-CimInstance Win32_OperatingSystem -ErrorAction Stop).BuildNumber}catch{};if ($build -lt 18362) { throw 'Windows 10 1903 or Windows 11 required.' }
    if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) { throw 'Windows curl.exe is missing. Update Windows or install curl from its official source.' }
}
function Assert-NvidiaDriver([bool]$Blackwell=$false) {
    $smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
    if (-not $smi) { throw 'NVIDIA driver not detected. Install/update it from nvidia.com and restart Windows before downloading a model.' }
    $lines = @(& $smi.Source --query-gpu=index,name,driver_version,memory.total --format=csv,noheader,nounits)
    Assert-MaxExit 'nvidia-smi failed'
    if ($lines.Count -lt 1) { throw 'No NVIDIA GPU detected.' }
    $first = $lines[0] -split ',' | ForEach-Object {$_.Trim()}
    if ($first.Count -lt 4 -or $first[2] -notmatch '^(\d+)\.') { throw 'Cannot determine GPU or driver version.' }
    $branch=[int]$Matches[1]
    if ($branch -lt 580) { throw 'NVIDIA R580 or newer is required. Update the driver and restart Windows.' }
    if ($Blackwell -and $first[1] -notmatch 'RTX\s+50\d{2}') { throw 'GPU 0 is not identified as a GeForce RTX 50-series Blackwell GPU. Use PolyStrata or check the GPU configuration.' }
    Write-Host ('GPU 0: {0}; driver {1}; VRAM {2} MiB' -f $first[1],$first[2],$first[3])
    try { $os=Get-CimInstance Win32_OperatingSystem -ErrorAction Stop; if ($os.FreePhysicalMemory -lt 8MB) { Write-Warning 'Less than 8 GiB available RAM. Close heavy programs before starting inference.' } } catch {}
}
function Test-MaxHash([string]$Path,[string]$Sha) {
    return (Test-Path -LiteralPath $Path -PathType Leaf) -and ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() -eq $Sha.ToLowerInvariant())
}
function Verified-Download([string]$Url,[string]$Dest,[string]$Sha) {
    if ($Sha -notmatch '^[0-9a-fA-F]{64}$' -or $Url -notmatch '^https://') { throw 'Invalid pinned download.' }
    New-Item -ItemType Directory -Path (Split-Path -Parent $Dest) -Force | Out-Null
    if (Test-Path -LiteralPath $Dest) {
        Write-Host "Checking existing file: $Dest"
        if (Test-MaxHash $Dest $Sha) { return }
        throw "Existing file does not match SHA-256. Rename it before retrying: $Dest"
    }
    $part = "$Dest.partial"
    $curl = Get-Command curl.exe -ErrorAction Stop
    Write-Host "Downloading (resumable): $Dest"
    & $curl.Source --fail --location --proto '=https' --proto-redir '=https' --retry 3 --connect-timeout 30 --continue-at - --output $part -- $Url
    $code=$LASTEXITCODE
    # An interruption after the last byte can leave a complete .partial. Verify it even after HTTP 416.
    if ($code -ne 0 -and $code -notin @(22,33)) { throw "Download failed ($code); partial retained: $part. Run the same installation again." }
    if (-not (Test-Path -LiteralPath $part -PathType Leaf)) { throw "No downloaded file (curl $code)." }
    Write-Host 'Verifying SHA-256 (large models can take time)...'
    if (-not (Test-MaxHash $part $Sha)) {
        if ($code -ne 0) { throw "Download incomplete or remote does not support resume ($code); partial retained: $part. If repeated, rename the partial file before retrying." }
        throw "SHA-256 mismatch; nothing executed. Rename or remove $part before retrying."
    }
    [IO.File]::Move($part,$Dest)
}
function Require-RemainingDisk([string]$Dest,[double]$TargetGiB,[double]$OverheadGiB=5) {
    $already=0
    if (Test-Path -LiteralPath $Dest -PathType Leaf) { $already=(Get-Item -LiteralPath $Dest).Length }
    elseif (Test-Path -LiteralPath "$Dest.partial" -PathType Leaf) { $already=(Get-Item -LiteralPath "$Dest.partial").Length }
    $needed=[math]::Max(0,$TargetGiB*1GB-$already)+$OverheadGiB*1GB
    $disk=[IO.DriveInfo]::new([IO.Path]::GetPathRoot($HomeRoot))
    if ($disk.AvailableFreeSpace -lt $needed) { throw ('Not enough disk space: need about {0:N1} more GiB, available {1:N1} GiB.' -f ($needed/1GB),($disk.AvailableFreeSpace/1GB)) }
}
function Expand-MaxPinned($Info,[string]$Destination,[string]$RequiredFile) {
    if (Test-Path -LiteralPath (Join-Path $Destination $RequiredFile) -PathType Leaf) { return }
    if (Test-Path -LiteralPath $Destination) { throw "Incomplete directory: $Destination. Rename it and retry; downloads are preserved." }
    $zip=Join-Path $DownloadRoot ("$($Info.version)-$($Info.name)")
    Verified-Download $Info.url $zip $Info.sha256
    $stage=Join-Path $RuntimeRoot ('stage-'+[Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $stage | Out-Null
    try {
        Expand-Archive -LiteralPath $zip -DestinationPath $stage
        $hits=@(Get-ChildItem -LiteralPath $stage -Recurse -File -Filter $RequiredFile)
        if ($hits.Count -ne 1) { throw "Unexpected archive structure: $RequiredFile" }
        [IO.Directory]::Move($hits[0].Directory.FullName,$Destination)
    } finally { if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force } }
}
function Ensure-MaxUv {
    $uv=Join-Path $UvHome 'uv.exe'
    Expand-MaxPinned $BootstrapManifest.uv $UvHome 'uv.exe'
    $version=(& $uv --version | Out-String).Trim()
    Assert-MaxExit 'Local uv failed'
    if ($version -notmatch ('^uv '+[regex]::Escape([string]$BootstrapManifest.uv.version)+'(?:\s|$)')) { throw 'Local uv version differs from the pinned release.' }
    Write-Host "Local $version"
    return $uv
}
function Ensure-MaxCublas {
    $dllNames=@('cublas64_13.dll','cublasLt64_13.dll')
    if ((Test-Path -LiteralPath (Join-Path $CublasHome $dllNames[0]) -PathType Leaf) -and (Test-Path -LiteralPath (Join-Path $CublasHome $dllNames[1]) -PathType Leaf)) {
        $env:PATH="$CublasHome;$env:PATH"; return
    }
    if (Test-Path -LiteralPath $CublasHome) { throw "Incomplete cuBLAS folder: $CublasHome. Rename it and retry." }
    $info=$BootstrapManifest.cublas; $zip=Join-Path $DownloadRoot $info.name
    Verified-Download $info.url $zip $info.sha256
    $stage=Join-Path $RuntimeRoot ('cublas-stage-'+[Guid]::NewGuid().ToString('N'))
    $target=Join-Path $stage 'runtime'
    New-Item -ItemType Directory -Path $target -Force | Out-Null
    try {
        Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $stage 'archive')
        foreach($dll in $dllNames) {
            $hits=@(Get-ChildItem -LiteralPath (Join-Path $stage 'archive') -Recurse -File -Filter $dll | Where-Object {$_.Directory.Name -eq 'x64'})
            if ($hits.Count -ne 1) { throw "Unexpected NVIDIA archive structure: $dll" }
            Copy-Item -LiteralPath $hits[0].FullName -Destination $target
        }
        $license=@(Get-ChildItem -LiteralPath (Join-Path $stage 'archive') -Recurse -File -Filter 'LICENSE*')
        if($license.Count -gt 0){Copy-Item -LiteralPath $license[0].FullName -Destination (Join-Path $target 'LICENSE.txt')}
        [IO.Directory]::Move($target,$CublasHome)
    } finally { if(Test-Path -LiteralPath $stage){Remove-Item -LiteralPath $stage -Recurse -Force} }
    $env:PATH="$CublasHome;$env:PATH"
}
function Ensure-MaxPythonVenv([string]$Directory) {
    $exe=Join-Path $Directory 'Scripts\python.exe'
    if (Test-Path -LiteralPath $exe -PathType Leaf) { & $exe -c 'import sys; assert sys.version_info >= (3,10)' | Out-Null; Assert-MaxExit 'Local Python environment failed'; return $exe }
    $uv=Ensure-MaxUv
    & $uv venv --managed-python --python 3.12 --seed $Directory | Out-Host
    Assert-MaxExit 'Local Python setup failed'
    if(-not (Test-Path -LiteralPath $exe -PathType Leaf)){throw 'Python environment not created.'}
    return $exe
}
function Install-MaxOpenCode {
    Expand-MaxPinned $BootstrapManifest.opencode (Split-Path -Parent $LocalOpenCode) 'opencode.exe'
    $version=(& $LocalOpenCode --version | Out-String).Trim()
    Assert-MaxExit 'OpenCode version check failed'
    if($version -notmatch ('(?m)^\s*v?'+[regex]::Escape([string]$BootstrapManifest.opencode.version)+'(?:\s|$)')){throw 'OpenCode version differs from pinned release.'}
    Write-Host "OpenCode $version binary: $LocalOpenCode"
}
