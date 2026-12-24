param([ValidateSet('InstallSwift','InstallBase','Start','Connect','Bench','UltraBench','FullBench','SelfTest','ImportKnowledge','Attach','Mapped','Direct','DFlash','DeepBench','MemoryDoctor','SessionBench','InstallOpenCode','OpenCodeLocal','StopManaged','Smoke')][string]$Action='Start')
$ErrorActionPreference='Stop'
$Root=$PSScriptRoot
. (Join-Path $Root 'Layout.ps1')
Initialize-MaxLayout
. (Join-Path $Root 'Bootstrap.ps1')
. (Join-Path $Root 'OpenWorkspace.ps1')
. (Join-Path $Root 'ManagedService.ps1')
$Tag='v0.2.20-poly.16'
$Poly=$PolyHome
$Term=Join-Path $Poly 'terminal'
$State=Join-Path $ConfigRoot 'selected.json'
$Python=Join-Path $Term '.venv\Scripts\python.exe'
$BackendPort=8080; $GatewayPort=8090; $Ctx=16384
function Say($text) { Write-Host $text -ForegroundColor Cyan }
function Get-Health($port) { try { return Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 2 } catch { return $null } }
function Test-Port($port) {
  $c=New-Object Net.Sockets.TcpClient
  try { $a=$c.BeginConnect('127.0.0.1',$port,$null,$null); if(-not $a.AsyncWaitHandle.WaitOne(500)){return $false}; $c.EndConnect($a); return $true } catch {return $false} finally {$c.Dispose()}
}
function Require-Python {
  if(Test-Path -LiteralPath $Python){return $Python}
  $bp=Get-MaxPython; if($bp -and (Test-Path -LiteralPath $bp)){return $bp}
  $p=Get-Command python.exe -ErrorAction SilentlyContinue
  if($p){ & $p.Source -c 'import sys; assert sys.version_info >= (3,10)' 2>$null; if($LASTEXITCODE -eq 0){return $p.Source} }
  throw 'Local Python is not installed yet. Use START_MAX.bat to install a model first.'
}
function Require-Idle {
  if((Test-Port $BackendPort) -or (Test-Port $GatewayPort)){throw 'Port 8080 or 8090 is busy. Close the existing Qwen MAX / PolyStrata windows before installing or switching models.'}
}
function Get-Selection {
  if(-not (Test-Path -LiteralPath $State)){throw 'Run the installer first.'}
  $s=Get-Content -LiteralPath $State -Raw | ConvertFrom-Json
  if($s.family -notin @('qwen4-gsq-swift','qwen4')){throw 'Invalid model selection'}
  if($s.family -eq 'qwen4-gsq-swift' -and $s.model -ne 'IQ2_S'){throw 'Invalid Swift quant'}
  if($s.family -eq 'qwen4' -and $s.model -ne 'UD-IQ2_XS'){throw 'Invalid base quant'}
  return $s
}
function Get-ConfigPath($s) { return Join-Path $Term ('strata-'+$s.family+'-'+$s.model.ToLowerInvariant()+'.json') }
function Get-Poly {
  if(Test-Path -LiteralPath (Join-Path $Poly 'START-HERE.bat')){return}
  if(Test-Path -LiteralPath $Poly){throw 'Incomplete PolyStrata folder. Rename it before retrying.'}
  $tmp=Join-Path $RuntimeRoot ('.download-'+[Guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $tmp | Out-Null
  try {
    Say "Downloading official PolyStrata source release $Tag ..."
    $zip=Join-Path $DownloadRoot ('PolyStrata-'+$Tag+'-source.zip')
    [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
    if(-not (Test-Path -LiteralPath $zip -PathType Leaf)){
      $partial="$zip.partial"; $curl=Get-Command curl.exe -ErrorAction Stop
      & $curl.Source --fail --location --proto '=https' --proto-redir '=https' --retry 3 --connect-timeout 30 --continue-at - --output $partial -- "https://github.com/simplexai-labs/PolyStrata/archive/refs/tags/$Tag.zip"
      if($LASTEXITCODE -ne 0){throw 'PolyStrata source download failed. Retry; partial retained.'}
      [IO.File]::Move($partial,$zip)
    }
    Expand-Archive -LiteralPath $zip -DestinationPath $tmp
    $dirs=@(Get-ChildItem -LiteralPath $tmp -Directory | Where-Object {Test-Path -LiteralPath (Join-Path $_.FullName 'START-HERE.bat')})
    if($dirs.Count -ne 1){throw 'Unexpected official archive layout'}
    Move-Item -LiteralPath $dirs[0].FullName -Destination $Poly
  } finally { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }
}
function Install-Model($family,$model,$drafter='mtp') {
  Require-Idle
  Assert-MaxPlatform; Assert-NvidiaDriver
  $disk=[IO.DriveInfo]::new([IO.Path]::GetPathRoot($HomeRoot))
  $s=[pscustomobject]@{family=$family;model=$model;drafter=$drafter}
  $existing=@(Get-ChildItem -LiteralPath $PolyModels -Recurse -File -ErrorAction SilentlyContinue); if($disk.AvailableFreeSpace -lt 5GB -or ($existing.Count -eq 0 -and $disk.AvailableFreeSpace -lt 55GB)){throw 'Need 55 GiB for a fresh PolyStrata install; existing downloads are retained.'}; if($disk.AvailableFreeSpace -lt 55GB){Write-Warning 'Resume: verify remaining free space in upstream installer.'}
  Say 'Close memory-heavy applications. Keep the Windows page file enabled.'
  Say "Model: $family / $model. Official setup downloads the model and checks its pinned hashes."
  Get-Poly
  # Use a private managed Python instead of upstream global Python installer.
  $localPython=Ensure-MaxPythonVenv (Join-Path $Term '.venv')
  Push-Location $Term
  try {
    & $localPython (Join-Path $Term 'setup.py') --family $family --model $model --context $Ctx --kv q8_0 --vision no --backend cuda --host 127.0.0.1 --port $BackendPort --data-dir $PolyModels --parallel 1 --mtp on --drafter $drafter --setup --no-start
    if($LASTEXITCODE -ne 0){throw "PolyStrata installer returned exit code $LASTEXITCODE"}
  } finally {Pop-Location}
  $cfg=Get-ConfigPath $s
  if(-not (Test-Path -LiteralPath $cfg)){throw "Expected config missing: $cfg. See the upstream install log; no model was selected."}
  Write-MaxJson $State $s
  Write-MaxText (Join-Path $ConfigRoot 'engine-selected.txt') 'polystrata'
  Say 'Installation completed. Starting selected model.'
}
function Start-Gateway($p,$context) {
  if(Test-Port $GatewayPort){throw 'Gateway port 8090 is occupied. Close the other gateway first.'}
  $script=Join-Path $Root 'qwenmax.py'
  $argLine='"{0}" serve --backend-port {1} --port {2} --context {3}' -f $script,$BackendPort,$GatewayPort,$context
  $proc=Start-Process -FilePath $p -ArgumentList $argLine -WorkingDirectory $Root -PassThru
  for($i=0;$i -lt 20;$i++){if($proc.HasExited){throw 'Qwen MAX gateway exited. Check Python.'}; if(Test-Port $GatewayPort){Open-MaxWorkspace; return}; Start-Sleep -Milliseconds 250}
  throw 'Gateway did not start.'
}
function Start-Model($mode='upstream') {
  $s=Get-Selection; $p=$Python; if(-not (Test-Path -LiteralPath $p -PathType Leaf) -or -not (Test-Path -LiteralPath (Join-Path $Term 'serve\server.py'))){throw 'PolyStrata environment incomplete. Run its installer again.'}
  if(Test-Port $BackendPort){throw 'Backend port 8080 already occupied. Close the server or use ATTACH_EXISTING.bat explicitly.'}
  if(Test-Port $GatewayPort){throw 'Gateway already running. Close its console before starting a new model.'}
  $original=Get-ConfigPath $s; $runtime=Join-Path $Term 'qwenmax-runtime.json'
  & $p (Join-Path $Root 'backend_config.py') $original $runtime --mode $mode
  if($LASTEXITCODE -ne 0){throw 'Failed to generate runtime config'}
  $server=Join-Path $Term 'serve\server.py'
  $engineCmd=@($p,$server,'--engine','strata','--config',$runtime,'--port',[string]$BackendPort)
  $gatewayCmd=@($p,(Join-Path $Root 'qwenmax.py'),'serve','--backend-port',[string]$BackendPort,'--port',[string]$GatewayPort,'--context',[string]$Ctx)
  Start-MaxManagedPair $p 'polystrata' $engineCmd $Term $gatewayCmd
  Write-MaxText (Join-Path $ConfigRoot 'engine-selected.txt') 'polystrata'
  Say 'Workspace opens while model loads. Wait for READY. Use Stop in MAX launcher before switching.'
  Say 'Default PLE follows upstream. Compare mapped and direct explicitly.'

}
$operation=$null
try {
  if($Action -in @('InstallSwift','InstallBase','DFlash','Start','Mapped','Direct','Attach','InstallOpenCode')){$operation=Enter-MaxOperation}
  switch($Action){
    'InstallSwift' {Install-Model 'qwen4-gsq-swift' 'IQ2_S'; Start-Model}
    'InstallBase' {Install-Model 'qwen4' 'UD-IQ2_XS'; Start-Model}
    'DFlash' {$s=Get-Selection; Install-Model $s.family $s.model 'dflash2'; Start-Model}
    'Start' {Start-Model}
    'Mapped' {Start-Model 'mapped'}
    'Direct' {Start-Model 'direct'}
    'Attach' {
      $p=Require-Python; $h=Get-Health $BackendPort
      if($null -eq $h -or $h.status -ne 'ok'){throw 'Start your existing PolyStrata server on localhost:8080 first.'}
      if($h.max_context -and [int]$h.max_context -lt $Ctx){throw 'Existing server context is below 16384. Start it with at least 16K, or use qwenmax.py manually.'}
      Start-Gateway $p $Ctx
    }
    {$_ -in @('Connect','OpenCodeLocal')} {
      $p=Require-Python
      Add-Type -AssemblyName System.Windows.Forms
      $d=New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description='Select your OpenCode project folder'; $d.ShowNewFolderButton=$true
      if($d.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK){return}
      $v=$null
      $oc=Get-Command opencode -ErrorAction SilentlyContinue
      $ocPath=if(Test-Path -LiteralPath $LocalOpenCode -PathType Leaf){$LocalOpenCode}elseif($oc){$oc.Source}else{$null}
      if($Action -eq 'OpenCodeLocal'){ $ready=Get-Health $GatewayPort; if(-not $ready -or $ready.status -ne 'ok'){throw 'Wait for MAX READY before starting OpenCode.'} }; if($Action -eq 'OpenCodeLocal' -and -not $ocPath){throw 'Install local OpenCode first from MAX launcher.'}
      if($ocPath){try{$ver=(& $ocPath --version 2>$null | Out-String); if($ver -match '(?m)^\s*v?([12])\.\d+\.\d+'){$v=$Matches[1]}}catch{}}
      if(-not $v){$v=Read-Host 'OpenCode major version (1 or 2; Enter = 2)'; if(-not $v){$v='2'}}
      if($v -notin @('1','2')){throw 'Choose 1 or 2'}; Say "OpenCode schema version $v"
      $context=$Ctx; $health=Get-Health $GatewayPort; if($health.context){$context=[int]$health.context}elseif(Test-Path -LiteralPath (Join-Path $ConfigRoot 'engine-selected.txt')){if((Get-Content -LiteralPath (Join-Path $ConfigRoot 'engine-selected.txt') -Raw).Trim() -eq 'basalt' -and (Test-Path -LiteralPath (Join-Path $ConfigRoot 'basalt-selected.json'))){$sel=Get-Content -LiteralPath (Join-Path $ConfigRoot 'basalt-selected.json') -Raw|ConvertFrom-Json;$mf=Get-Content -LiteralPath (Join-Path $Root 'basalt_manifest.json') -Raw|ConvertFrom-Json;if($sel.context -in @(8192,16384)){$context=[int]$sel.context}else{$context=[int]$mf.profiles.PSObject.Properties[$sel.profile].Value.context}}}
      $mcpMode=if($Action -eq 'OpenCodeLocal'){'compact'}else{Read-Host 'MAX tools: compact (Enter) or full (F)'}; $mcpArgs=@(); if($mcpMode -ne 'F'){$mcpArgs+=@('--compact')}; & $p (Join-Path $Root 'ultra_connect.py') $d.SelectedPath --version $v --context $context @mcpArgs
      if($LASTEXITCODE -ne 0){& $p (Join-Path $Root 'ultra_connect.py') --fragment --version $v --context $context @mcpArgs | Set-Content -Encoding UTF8 (Join-Path $ConfigRoot 'opencode-fragment.json'); throw 'Existing project config was not changed. See opencode-fragment.json and README.'}
      Say 'Open that project in OpenCode and select qwenmax/qwen-max in /models.'
      if($Action -eq 'OpenCodeLocal'){Start-Process -FilePath $ocPath -ArgumentList '--model qwenmax/qwen-max' -WorkingDirectory $d.SelectedPath}
      elseif(-not $ocPath){Say 'OpenCode not found; install local CLI from MAX launcher or use your existing desktop app.'}
    }
    'InstallOpenCode' {Assert-MaxPlatform;Install-MaxOpenCode}
    'StopManaged' {$p=Require-Python;& $p (Join-Path $Root 'service_manager.py') stop;if($LASTEXITCODE -ne 0){throw 'Shutdown not confirmed; inspect logs.'}}
    'Smoke' {$p=Require-Python;& $p (Join-Path $Root 'first_run_test.py');if($LASTEXITCODE -ne 0){throw 'First model check did not pass; see reports and logs.'}}
    'MemoryDoctor' {$p=Require-Python;& $p (Join-Path $Root 'memory_lab.py') doctor;if($LASTEXITCODE -ne 0){throw 'Memory diagnostics failed'}}
    'SessionBench' {$p=Require-Python;& $p (Join-Path $Root 'session_bench.py');if($LASTEXITCODE -ne 0){throw 'Session benchmark failed'}}
    'SelfTest' { $p=Require-Python; Push-Location $Root;try{& $p -m unittest test_qwenmax test_ultra test_memory_lab test_performance test_recovery test_workspace test_portable test_engineering -v;if($LASTEXITCODE -ne 0){throw 'Self-test failed'}}finally{Pop-Location} }
    'ImportKnowledge' { $p=Require-Python; Add-Type -AssemblyName System.Windows.Forms; $d=New-Object System.Windows.Forms.OpenFileDialog; $d.Filter='UTF-8 text|*.txt;*.md;*.csv;*.json;*.py;*.rst'; if($d.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK){return}; & $p (Join-Path $Root 'ultra_tools.py') import $d.FileName; if($LASTEXITCODE -ne 0){throw 'Import failed'} }
    {$_ -in @('UltraBench','FullBench')} { $p=Require-Python; $h=Get-Health $GatewayPort; if($null -eq $h -or $h.status -ne 'ok'){throw 'Start MAX and wait for READY first.'}; $label=Read-Host 'Report label (engine, quant, profile)';if(-not $label){$label=$h.engine};$argsList=@('--label',$label);if($Action -eq 'FullBench'){$argsList+=@('--full','--repeat','2','--modes','raw','adaptive','deep','tools')}; & $p (Join-Path $Root 'benchmark_ultra.py') @argsList; if($LASTEXITCODE -ne 0){throw 'Benchmark failed'} }
    'DeepBench' { $p=Require-Python; $h=Get-Health $GatewayPort; if($null -eq $h -or $h.status -ne 'ok'){throw 'Start MAX and wait for READY first.'}; $label=Read-Host 'Report label (engine, quant, PLE/profile)';if(-not $label){$label=$h.engine}; & $p (Join-Path $Root 'deep_benchmark.py') --label $label; if($LASTEXITCODE -ne 0){throw 'Benchmark incomplete or quality gate failed; see saved report.'} }
    'Bench' { $p=Require-Python; $h=Get-Health $GatewayPort; if($null -eq $h -or $h.status -ne 'ok'){throw 'Start Qwen MAX and wait for READY first.'}; $label=if($h.engine -eq 'basalt'){if(Test-Path -LiteralPath (Join-Path $ConfigRoot 'basalt-selected.json')){$bs=Get-Content -LiteralPath (Join-Path $ConfigRoot 'basalt-selected.json') -Raw|ConvertFrom-Json; "basalt-stq-$($bs.quant)-$($bs.profile)-$($bs.lab)"}else{'basalt-external'}}elseif(Test-Path -LiteralPath $State){$s=Get-Selection; "$($s.family)-$($s.model)-$($s.drafter)"}else{'external'}; & $p (Join-Path $Root 'benchmark.py') --label $label --repeat 2; if($LASTEXITCODE -ne 0){throw 'Benchmark failed'} }
  }
} catch {Write-Host "ERROR: $_" -ForegroundColor Red; exit 1} finally {if($operation){$operation.Dispose()}}
