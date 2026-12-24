$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Layout.ps1')
Initialize-MaxLayout
$py=Get-MaxPython
if($py){
    & $py (Join-Path $AppRoot 'support_report.py')
    if($LASTEXITCODE -eq 0){exit 0}
    Write-Warning 'Python diagnostic failed; collecting minimal pre-install metadata instead.'
}
function Has([string]$Path){Test-Path -LiteralPath $Path -PathType Leaf}
$info=@{schema=1;mode='pre-install';created_utc=[DateTime]::UtcNow.ToString('o');version='5.5.0';hardware=@{};components=@{};basalt_packs=@{};privacy='Allowlisted metadata only. No raw logs, prompts, knowledge, project paths, commands or keys. Review before sharing.'}
try{$os=Get-CimInstance Win32_OperatingSystem -ErrorAction Stop;$info.hardware.ram_total_mib=[math]::Floor($os.TotalVisibleMemorySize/1024);$info.hardware.ram_available_mib=[math]::Floor($os.FreePhysicalMemory/1024);$info.os_build=[int]$os.BuildNumber}catch{}
try{$disk=[IO.DriveInfo]::new([IO.Path]::GetPathRoot($HomeRoot));$info.disk_free_gib=[math]::Round($disk.AvailableFreeSpace/1GB,2)}catch{}
try{$smi=Get-Command nvidia-smi.exe -ErrorAction Stop;$rows=@(& $smi.Source --query-gpu=name,driver_version,memory.total,memory.free --format=csv,noheader,nounits);if($LASTEXITCODE -eq 0 -and $rows.Count -gt 0){$v=@($rows[0] -split ','|ForEach-Object{$_.Trim()});if($v.Count -eq 4){if($v[0] -match '^(NVIDIA|GeForce|RTX|Tesla|Quadro)[A-Za-z0-9 .()+_-]{1,90}$'){$info.hardware.gpu=$v[0]};if($v[1] -match '^\d{2,5}(\.\d{1,5}){0,3}$'){$info.hardware.driver=$v[1]};if($v[2] -match '^\d{1,7}$'){$info.hardware.vram_total_mib=[int]$v[2]};if($v[3] -match '^\d{1,7}$'){$info.hardware.vram_free_mib=[int]$v[3]}}}}catch{}
$info.components=@{uv=(Has (Join-Path $UvHome 'uv.exe'));cublas=(Has (Join-Path $CublasHome 'cublas64_13.dll'));basalt=(Has (Join-Path $BasaltHome 'bin\basalt.exe'));polystrata=(Has (Join-Path $PolyHome 'terminal\setup.py'));opencode=(Has $LocalOpenCode);python=[bool]$py}
try{$m=Get-MaxJson (Join-Path $AppRoot 'basalt_manifest.json');foreach($quant in @('2.00','2.50')){$name=$m.packs.PSObject.Properties[$quant].Value.name;if($name -match '^[A-Za-z0-9._-]+\.basalt$'){$p=Join-Path $BasaltModels $name;$row=@{complete_file_bytes=$null;partial_file_bytes=$null;hash_verified=$null};if(Has $p){$row.complete_file_bytes=(Get-Item -LiteralPath $p).Length};if(Has "$p.partial"){$row.partial_file_bytes=(Get-Item -LiteralPath "$p.partial").Length};$info.basalt_packs[$quant]=$row}}}catch{}
$out=Join-Path $ReportsRoot ('support-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8)+'.json');Write-MaxJson $out $info
Write-Host "Support report saved: $out. Review it before sharing."
