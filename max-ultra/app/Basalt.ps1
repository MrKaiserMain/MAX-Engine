param([ValidateSet('Install','Start','Attach','Tune','TuneFull','TuneAgent','TuneHybrid','TuneHybridFull','StartHybrid','StartTuned','StartRAM4','StartRAM6','StartRAM8','StartVariant')][string]$Action='Start',[ValidateSet('2.00','2.50')][string]$Quant='2.00',[ValidateSet('safe','balanced','mapped','dflash','nvfp4-kv')][string]$Profile='safe',[ValidateSet('spec32','cacheoff','cache4')][string]$Variant='spec32')
$ErrorActionPreference='Stop'
$Root=$PSScriptRoot
. (Join-Path $Root 'Layout.ps1')
Initialize-MaxLayout
. (Join-Path $Root 'Bootstrap.ps1')
. (Join-Path $Root 'OpenWorkspace.ps1')
. (Join-Path $Root 'ManagedService.ps1')
$Basalt=$BasaltHome; $Manifest=Get-Content -LiteralPath (Join-Path $Root 'basalt_manifest.json') -Raw | ConvertFrom-Json
$Exe=Join-Path $Basalt 'bin\basalt.exe';$Python=Join-Path $Basalt '.venv\Scripts\python.exe';$State=Join-Path $ConfigRoot 'basalt-selected.json';$EngineMarker=Join-Path $ConfigRoot 'engine-selected.txt'
function Say($s){Write-Host $s -ForegroundColor Cyan}
function Test-Port($port){$c=New-Object Net.Sockets.TcpClient;try{$a=$c.BeginConnect('127.0.0.1',$port,$null,$null);if(-not $a.AsyncWaitHandle.WaitOne(500)){return $false};$c.EndConnect($a);return $true}catch{return $false}finally{$c.Dispose()}}
function Idle {if((Test-Port 8080) -or (Test-Port 8090)){throw 'Close the existing model and Qwen MAX windows first. Only one engine may use the GPU.'}}
function Check-Exit($s){if($LASTEXITCODE -ne 0){throw "$s (exit $LASTEXITCODE)"}}
function Ensure-Basalt {
  $uv=Ensure-MaxUv
  if(-not (Test-Path -LiteralPath $Exe)){
    if(Test-Path -LiteralPath $Basalt){throw 'Incomplete Basalt directory. Rename it, then retry.'}
    $dl=$DownloadRoot
    $zip=Join-Path $dl $Manifest.asset
    Verified-Download "https://github.com/jesdga95/basalt/releases/download/$($Manifest.release)/$($Manifest.asset)" $zip $Manifest.asset_sha256
    $tmp=Join-Path $RuntimeRoot ('basalt-stage-'+[Guid]::NewGuid().ToString('N'));New-Item -ItemType Directory -Path $tmp | Out-Null
    try {Expand-Archive -LiteralPath $zip -DestinationPath $tmp
      $candidate=@(Get-ChildItem -LiteralPath $tmp -Filter 'basalt.exe' -Recurse -File | Where-Object {$_.Directory.Name -eq 'bin' -and (Test-Path -LiteralPath (Join-Path $_.Directory.Parent.FullName 'uv.lock'))})
      if($candidate.Count -ne 1){throw 'Unexpected official archive layout'}
      Move-Item -LiteralPath $candidate[0].Directory.Parent.FullName -Destination $Basalt
    }finally{if(Test-Path -LiteralPath $tmp){Remove-Item -LiteralPath $tmp -Recurse -Force}}
  }
  Ensure-MaxCublas
  Push-Location $Basalt;try{& $uv sync --locked --managed-python;Check-Exit 'uv sync failed'}finally{Pop-Location}
  Push-Location $Basalt
  try{& $Exe doctor;Check-Exit 'Basalt doctor failed BEFORE model download. See logs; driver or Visual C++ runtime may need attention.'}finally{Pop-Location}
}
function Save-Selection($q,$p,$lab,$context){Write-MaxJson $State @{quant=$q;profile=$p;lab=$lab;context=$context}}
function Start-Gateway($p,$model,$context){
  $script=Join-Path $Root 'qwenmax.py'
  $argsLine='"{0}" serve --engine basalt --upstream-model "{1}" --context {2} --backend-port 8080 --port 8090' -f $script,$model,$context
  $g=Start-Process -FilePath $p -ArgumentList $argsLine -WorkingDirectory $Root -PassThru
  for($i=0;$i -lt 40;$i++){if($g.HasExited){throw 'Gateway exited. Check console.'};if(Test-Port 8090){Open-MaxWorkspace;return};Start-Sleep -Milliseconds 250}
  throw 'Gateway failed to bind.'
}
function Start-Basalt($q,$p,[string]$Lab=''){
  Idle
  if(-not (Test-Path -LiteralPath $Exe) -or -not (Test-Path -LiteralPath $Python)){throw 'Install Basalt first using 05_INSTALL_BASALT.bat.'}
  $info=$Manifest.packs.PSObject.Properties[$q].Value;$pack=Join-Path $BasaltModels $info.name
  if(-not (Test-Path -LiteralPath $pack -PathType Leaf)){throw 'This quant is not installed. Run the corresponding installer.'}
  $ver=(& $Exe --version 2>&1|Out-String);Check-Exit 'Basalt version check failed';if($ver -notmatch ('(?<![0-9])v?'+[regex]::Escape($Manifest.release.TrimStart('v'))+'(?![0-9])')){throw 'Basalt release differs from pinned profile'}
  $ctx=[int]$Manifest.profiles.PSObject.Properties[$p].Value.context;$cfg=Join-Path $Basalt 'qwenmax-runtime.json'
  if($Lab -eq 'hybrid'){& $Python (Join-Path $Root 'hybrid_lab.py') config --pack $pack --exe $Exe --out $cfg;Check-Exit 'Hybrid profile unavailable; use BASALT_SAFE.bat to restore the baseline';$ctx=[int]((Get-Content -LiteralPath $cfg -Raw|ConvertFrom-Json).models[0].'max-context')}
  elseif($Lab){$labArgs=@('config','--pack',$pack,'--out',$cfg);if($Lab -eq 'winner'){$labArgs+='--winner'}else{$labArgs+=@('--variant',$Lab)};& $Python (Join-Path $Root 'memory_lab.py') @labArgs;Check-Exit 'Memory Lab profile unavailable';$ctx=[int]((Get-Content -LiteralPath $cfg -Raw|ConvertFrom-Json).models[0].'max-context')}
  else{& $Python (Join-Path $Root 'ultra_engine.py') config --quant $q --profile $p --pack $pack --out $cfg; Check-Exit 'Config generation failed'}
  Push-Location $Basalt;try{& $Exe config check $cfg;Check-Exit 'Basalt config validation failed'}finally{Pop-Location}
  $engineCmd=@($Exe,'serve','--config',$cfg)
  $gatewayCmd=@($Python,(Join-Path $Root 'qwenmax.py'),'serve','--engine','basalt','--upstream-model','qwen4','--context',[string]$ctx,'--backend-port','8080','--port','8090')
  Start-MaxManagedPair $Python 'basalt' $engineCmd $Basalt $gatewayCmd
  Save-Selection $q $p $Lab $ctx; Write-MaxText $EngineMarker 'basalt'
  Say "Basalt STQ $q / $p launched. Wait for READY. Use the launcher Stop button before switching engines."
}
$operation=$null
try {
 $operation=Enter-MaxOperation
 switch($Action){
  'Install' {
   Idle; Assert-MaxPlatform; Assert-NvidiaDriver $true
   $info=$Manifest.packs.PSObject.Properties[$Quant].Value
   $pack=Join-Path $BasaltModels $info.name
   Require-RemainingDisk $pack ([double]$info.size_gib) 8
   Say 'Step 1/3: local Basalt, uv, Python and cuBLAS. The GPU driver is not modified.'
   Ensure-Basalt
   Say 'Step 2/3: downloading Qwen model. Repeating this action resumes incomplete downloads.'
   Verified-Download "https://huggingface.co/$($Manifest.repo)/resolve/main/$($info.name)" $pack $info.sha256
   # Remember a complete installation even if the first inference launch fails.
   Save-Selection $Quant $Profile '' ([int]$Manifest.profiles.PSObject.Properties[$Profile].Value.context)
   Write-MaxText $EngineMarker 'basalt'
   Say 'Step 3/3: starting managed engine and gateway.'
   Start-Basalt $Quant $Profile
  }
  'Start' {if(-not (Test-Path -LiteralPath $State)){throw 'Install a Basalt pack first.'};$s=Get-Content -LiteralPath $State -Raw|ConvertFrom-Json;if($s.quant -notin @('2.00','2.50') -or $s.profile -notin @('safe','balanced','mapped','dflash','nvfp4-kv')){throw 'Invalid Basalt selection'};$lab=[string]$s.lab;if($lab -notin @('','hybrid','winner','ram4','anchor','ram8','spec32','cacheoff','cache4')){throw 'Invalid saved Memory Lab profile'};if($PSBoundParameters.ContainsKey('Profile')){$s.profile=$Profile;$lab=''};Start-Basalt $s.quant $s.profile $lab}
  {$_ -in @('TuneHybrid','TuneHybridFull','StartHybrid')} {
    Idle
    if(-not (Test-Path -LiteralPath $State)){throw 'Install Basalt first.'}
    $s=Get-Content -LiteralPath $State -Raw|ConvertFrom-Json
    if($s.quant -notin @('2.00','2.50')){throw 'Invalid Basalt selection'}
    if($Action -eq 'StartHybrid'){Start-Basalt $s.quant 'safe' 'hybrid'}
    else {
      $info=$Manifest.packs.PSObject.Properties[$s.quant].Value;$pack=Join-Path $BasaltModels $info.name
      $hybridArgs=@('tune','--pack',$pack,'--exe',$Exe)
      if($Action -eq 'TuneHybridFull'){$hybridArgs+='--full'}
      & $Python (Join-Path $Root 'hybrid_lab.py') @hybridArgs;Check-Exit 'Hybrid Lab interrupted or failed; previous selection unchanged'
    }
  }
  {$_ -in @('Tune','TuneFull','TuneAgent','StartTuned','StartRAM4','StartRAM6','StartRAM8','StartVariant')} {Idle;if(-not (Test-Path -LiteralPath $State)){throw 'Install a Basalt pack first.'};$s=Get-Content -LiteralPath $State -Raw|ConvertFrom-Json;if($s.quant -notin @('2.00','2.50')){throw 'Invalid Basalt selection'};if($Action -eq 'StartVariant'){Start-Basalt $s.quant 'safe' $Variant}elseif($Action -eq 'StartTuned'){Start-Basalt $s.quant 'safe' 'winner'}elseif($Action -in @('StartRAM4','StartRAM6','StartRAM8')){$v=@{'StartRAM4'='ram4';'StartRAM6'='anchor';'StartRAM8'='ram8'};Start-Basalt $s.quant 'safe' $v[$Action]}else{$info=$Manifest.packs.PSObject.Properties[$s.quant].Value;$pack=Join-Path $BasaltModels $info.name;$argsList=@('tune','--pack',$pack,'--exe',$Exe);if($Action -eq 'TuneFull'){$argsList+='--full'};if($Action -eq 'TuneAgent'){$argsList+='--agent'};& $Python (Join-Path $Root 'memory_lab.py') @argsList;Check-Exit 'Calibration failed'}}
  'Attach' {if(Test-Port 8090){throw 'Gateway port 8090 busy'};if(-not (Test-Port 8080)){throw 'Start Basalt on 127.0.0.1:8080 first'};$model=Read-Host 'Basalt API model alias (Enter = qwen4)';if(-not $model){$model='qwen4'};if($model -notmatch '^[A-Za-z0-9._/-]{1,128}$'){throw 'Invalid alias'};$ctx=Read-Host 'Actual context (8192 / 16384 / 32768; Enter = 8192)';if(-not $ctx){$ctx='8192'};if($ctx -notin @('8192','16384','32768')){throw 'Unsupported context'};$p=$Python;if(-not (Test-Path -LiteralPath $p)){$p=(Get-Command python.exe -ErrorAction Stop).Source};Start-Gateway $p $model ([int]$ctx);Say 'Attached; engine not owned by MAX.'}
 }
}catch{Write-Host "ERROR: $_" -ForegroundColor Red;exit 1}finally{if($operation){$operation.Dispose()}}
