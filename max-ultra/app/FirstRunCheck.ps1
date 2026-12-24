$ErrorActionPreference='Continue'
. (Join-Path $PSScriptRoot 'Layout.ps1')
Write-Host 'Qwen MAX ULTRA 5.5 - read-only hardware check' -ForegroundColor Cyan
Write-Host "Installation: $HomeRoot"
$disk=[IO.DriveInfo]::new([IO.Path]::GetPathRoot($HomeRoot));Write-Host ('Free disk: {0:N1} GiB (35+ recommended for Basalt; 55+ for PolyStrata)' -f ($disk.AvailableFreeSpace/1GB))
try{$os=Get-CimInstance Win32_OperatingSystem -ErrorAction Stop;Write-Host ('RAM: {0:N1} GiB total, {1:N1} GiB available' -f ($os.TotalVisibleMemorySize/1MB),($os.FreePhysicalMemory/1MB));Write-Host $os.Caption}catch{Write-Host 'RAM unavailable; check Task Manager.'}
$smi=Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
if($smi){& $smi.Source --query-gpu=name,driver_version,memory.total,memory.free,pcie.link.gen.max,pcie.link.width.max --format=csv}else{Write-Host 'NVIDIA driver not detected. Install it from NVIDIA and restart Windows.' -ForegroundColor Yellow}
foreach($p in @((Join-Path $UvHome 'uv.exe'),(Join-Path $CublasHome 'cublas64_13.dll'),(Join-Path $BasaltHome 'bin\basalt.exe'),$LocalOpenCode)){Write-Host ("{0}: {1}" -f $p,(Test-Path -LiteralPath $p -PathType Leaf))}
Write-Host "Python: $(Get-MaxPython)"
Write-Host 'Basalt on 16 GiB RAM is experimental. Keep page file enabled; close heavy apps. R580+ driver required.'
Write-Host 'No machine settings were changed.'
