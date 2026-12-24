$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Layout.ps1')
Initialize-MaxLayout
. (Join-Path $AppRoot 'OpenWorkspace.ps1')
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$form=New-Object System.Windows.Forms.Form
$form.Text='Qwen MAX ULTRA 6.3 | Deterministic Native Engineering';$form.Size=[System.Drawing.Size]::new(790,780);$form.MinimumSize=[System.Drawing.Size]::new(650,560);$form.StartPosition='CenterScreen';$form.BackColor=[System.Drawing.Color]::FromArgb(20,23,26);$form.ForeColor=[System.Drawing.Color]::FromArgb(235,240,240);$form.Font=[System.Drawing.Font]::new('Segoe UI',10)
$layout=New-Object System.Windows.Forms.TableLayoutPanel;$layout.Dock='Fill';$layout.AutoScroll=$true;$layout.ColumnCount=1;$layout.RowCount=0;$layout.GrowStyle='AddRows';$layout.Padding=[System.Windows.Forms.Padding]::new(24,16,24,16)
[void]$layout.ColumnStyles.Add([System.Windows.Forms.ColumnStyle]::new([System.Windows.Forms.SizeType]::Percent,100));$form.Controls.Add($layout)
$buttons=@{}
function Add-Row($control,$height){$i=$layout.RowCount;$layout.RowCount=$i+1;[void]$layout.RowStyles.Add([System.Windows.Forms.RowStyle]::new([System.Windows.Forms.SizeType]::Absolute,$height));$layout.Controls.Add($control,0,$i)}
function Add-Text($text,$height,[bool]$title=$false){$l=New-Object System.Windows.Forms.Label;$l.Text=$text;$l.Dock='Fill';$l.AutoEllipsis=$true;if($title){$l.Font=[System.Drawing.Font]::new('Segoe UI',18,[System.Drawing.FontStyle]::Bold)}else{$l.ForeColor=[System.Drawing.Color]::FromArgb(169,182,188)};Add-Row $l $height;return $l}
function Start-Task($action){$path=Join-Path $AppRoot 'InstallTask.ps1';$line='-NoProfile -STA -ExecutionPolicy Bypass -File "{0}" -Action {1}' -f $path,$action;Start-Process powershell.exe -ArgumentList $line -WorkingDirectory $HomeRoot;}
function Add-Action($key,$text,[bool]$primary=$false){$b=New-Object System.Windows.Forms.Button;$b.Text=$text;$b.Dock='Fill';$b.TextAlign='MiddleLeft';$b.FlatStyle='Flat';$b.FlatAppearance.BorderColor=[System.Drawing.Color]::FromArgb(60,73,78);$b.BackColor=if($primary){[System.Drawing.Color]::FromArgb(31,83,66)}else{[System.Drawing.Color]::FromArgb(33,40,44)};$b.ForeColor=[System.Drawing.Color]::FromArgb(235,245,240);$b.Tag=$key;$b.Cursor=[System.Windows.Forms.Cursors]::Hand;$buttons[$key]=$b
 $b.Add_Click({param($sender,$eventArgs) try {switch($sender.Tag){
 'Main' {if($script:phase -in @('ready','loading','degraded')){Open-MaxWorkspace}elseif($script:hasSelection){Start-Task 'StartSelected'}else{Start-Task 'InstallBasalt'}}
 'LocalLab' {Start-Process -FilePath (Join-Path $HomeRoot 'LOCAL_LAB.bat') -WorkingDirectory $HomeRoot}
 'MissionLab' {Start-Process -FilePath (Join-Path $HomeRoot 'ENGINEERING_LAB.bat') -WorkingDirectory $HomeRoot}
 'CacheLab' {Start-Process -FilePath (Join-Path $HomeRoot 'CACHE_LAB.bat') -WorkingDirectory $HomeRoot}
 'EngineLab' {Start-Process -FilePath (Join-Path $HomeRoot 'ENGINE_LAB.bat') -WorkingDirectory $HomeRoot}
 'Folder' {Start-Process explorer.exe -ArgumentList ('"{0}"' -f $HomeRoot)}
 'Logs' {Start-Process explorer.exe -ArgumentList ('"{0}"' -f $LogsRoot)}
 'Help' {Start-Process notepad.exe -ArgumentList ('"{0}"' -f (Join-Path $HomeRoot 'START_RU.txt'))}
 'Advanced' {Start-Process -FilePath (Join-Path $AppRoot '00_START_HERE.bat') -WorkingDirectory $AppRoot}
 default {Start-Task $sender.Tag}
 }}catch{[void][System.Windows.Forms.MessageBox]::Show($_.Exception.Message,'Qwen MAX')}});Add-Row $b 41}
[void](Add-Text 'Qwen MAX ULTRA 6.3' 42 $true)
[void](Add-Text 'ПЕРВЫЙ ЗАПУСК  /  BLACKWELL  ·  Всё в одной папке' 28)
$disk=[IO.DriveInfo]::new([IO.Path]::GetPathRoot($HomeRoot));[void](Add-Text ("Диск: {0:N1} ГиБ свободно · для Basalt желательно 35+ ГиБ" -f ($disk.AvailableFreeSpace/1GB)) 25)
$statusLabel=Add-Text 'Проверка состояния…' 43;$taskLabel=Add-Text '' 34
Add-Action Main 'Установить Qwen и запустить' $true
[void](Add-Text 'Скачает Basalt, Qwen STQ 2.00, Python, uv и cuBLAS. Окно загрузки можно читать; при обрыве повторите установку.' 48)
Add-Action InstallBasalt 'Повторить / восстановить установку Basalt (без повторной загрузки готовых файлов)'
Add-Action StartNative 'MAX Engine — однократный запуск локальной сборки'
[void](Add-Text 'После сборки форка. Использует установленную STQ-модель, не меняет обычный запуск. Инструкция: docs/NATIVE_ENGINE.md.' 48)
Add-Action Stop 'Остановить MAX и его движок'
Add-Action Smoke 'Проверить модель: первый реальный тест'
Add-Action LocalLab 'Локальная лаборатория — инструменты без загрузки модели'
Add-Action EngineLab 'Engine Lab — экспериментальные AVX2-ядра (нужен C++ компилятор)'
Add-Action MissionLab 'Engineering Lab — профилирование, MTP и нативные испытания'
Add-Action CacheLab 'Expert Cache Lab — профили, предвыборка и Byte Lab'
Add-Action Diagnostics 'Диагностика ПК (до установки)'
Add-Action TuneHybrid 'Hybrid Lab — автоматический поиск CPU + GPU + RAM + SSD'
Add-Action StartHybrid 'Запустить подтверждённый Hybrid-профиль'
[void](Add-Text 'Только Basalt после первого успешного запуска. Остановите модель; калибровка займёт несколько запусков. При отсутствии выигрыша текущий профиль сохранится.' 48)
Add-Action InstallBase 'Резерв: установить PolyStrata / Qwen Base'
Add-Action InstallSwift 'Альтернатива: PolyStrata / Swift'
Add-Action InstallOpenCode 'Установить OpenCode CLI в папку MAX (необязательно)'
Add-Action OpenCode 'Открыть проект в OpenCode'
Add-Action Support 'Сохранить безопасный диагностический отчёт (без запросов и ключей)'
Add-Action Logs 'Открыть журналы ошибок и установки'
Add-Action Folder 'Открыть общую папку MAX'
Add-Action Help 'Инструкция и решение проблем'
Add-Action Advanced 'Дополнительно: калибровка, проверка пакета, база знаний, benchmark'
function Refresh-Status {
 $script:phase='not_started';$run=$null;$active=Get-MaxJson (Join-Path $ConfigRoot 'active.json')
 if($active -and [string]$active.id -match '^[0-9a-f]{32}$'){$run=Get-MaxJson (Join-Path (Join-Path $LogsRoot $active.id) 'status.json');if($run -and $run.id -eq $active.id){$script:phase=$run.state;if($script:phase -in @('starting','loading','ready','degraded','stopping') -and ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-[double]$run.heartbeat -gt 40)){$script:phase='stale'}}}
 $script:hasSelection=Test-Path -LiteralPath (Join-Path $ConfigRoot 'engine-selected.txt') -PathType Leaf
 $busy=$false;try{$f=[IO.File]::Open((Join-Path $ConfigRoot 'task.lock'),[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None);$f.Dispose()}catch{$busy=$true}
 $live=$script:phase -in @('starting','loading','ready','degraded','stopping');$task=Get-MaxJson (Join-Path $ConfigRoot 'task-status.json')
 $statusLabel.Text=switch($script:phase){'ready'{'READY · модель отвечает, можно работать'} 'loading'{'Загрузка модели · дождитесь READY'} 'starting'{'Запуск серверов…'} 'degraded'{'Движок временно не отвечает · проверьте журналы'} 'stopping'{'Остановка…'} 'stale'{'Потерян статус сервера · проверьте журналы и порты'} 'failed'{"Ошибка запуска: $($run.error)"} default{if($script:hasSelection){'Модель выбрана · сервер выключен'}else{'Первый запуск · модель ещё не установлена'}}}
 if($live -and $run.runtime_identity.kind -eq 'local-max-engine'){$statusLabel.Text+=' · MAX Engine (local)'}
 $taskLabel.Text=if($busy){"Выполняется: $($task.action) · смотрите окно задачи"}elseif($task -and $task.state -eq 'failed'){"Последняя задача: ошибка · $($task.message)"}elseif($task -and $task.state -eq 'running'){'Предыдущая задача была прервана. Можно повторить.'}else{'Выберите действие. Все логи сохраняются в logs.'}
 $buttons.Main.Text=if($live){'Открыть рабочее пространство MAX'}elseif($script:hasSelection){'Запустить выбранную модель'}else{'Установить Qwen и запустить'}
 $buttons.Main.Enabled=(-not $busy) -and $script:phase -notin @('starting','stopping','stale');$buttons.Stop.Enabled=(-not $busy) -and $live;$buttons.Smoke.Enabled=(-not $busy) -and $script:phase -eq 'ready'
 foreach($k in @('InstallBasalt','InstallBase','InstallSwift')){$buttons[$k].Enabled=(-not $busy) -and (-not $live) -and $script:phase -ne 'stale'}
 $basaltInstalled=(Test-Path -LiteralPath (Join-Path $ConfigRoot 'basalt-selected.json'));$buttons.TuneHybrid.Enabled=(-not $busy) -and (-not $live) -and $script:phase -ne 'stale' -and $basaltInstalled;$buttons.StartHybrid.Enabled=$buttons.TuneHybrid.Enabled -and (Test-Path -LiteralPath (Join-Path $ConfigRoot 'hybrid-winner.json'))
 $nativeRepo=Split-Path -Parent $HomeRoot
 $buttons.StartNative.Enabled=$buttons.TuneHybrid.Enabled -and ((Split-Path -Leaf $HomeRoot) -eq 'max-ultra') -and (Test-Path -LiteralPath (Join-Path $nativeRepo 'bin\basalt.exe') -PathType Leaf) -and (Test-Path -LiteralPath (Join-Path $nativeRepo '.venv\Scripts\python.exe') -PathType Leaf)
 $buttons.InstallOpenCode.Enabled=(-not $busy) -and (-not $live);$buttons.OpenCode.Enabled=(-not $busy) -and $script:phase -eq 'ready';$buttons.Diagnostics.Enabled=-not $busy;$buttons.LocalLab.Enabled=-not $busy;$buttons.EngineLab.Enabled=(-not $busy) -and (-not $live) -and $script:phase -ne 'stale';$buttons.CacheLab.Enabled=$buttons.EngineLab.Enabled;$buttons.MissionLab.Enabled=$buttons.EngineLab.Enabled;$buttons.Support.Enabled=-not $busy;$buttons.Advanced.Enabled=-not $busy
}
$timer=New-Object System.Windows.Forms.Timer;$timer.Interval=1200;$timer.Add_Tick({try{Refresh-Status}catch{$statusLabel.Text='Не удалось прочитать статус. Смотрите logs.'}});$form.Add_Shown({Refresh-Status;$timer.Start();$form.Activate()});$form.Add_FormClosed({$timer.Stop();$timer.Dispose()});[void]$form.ShowDialog()
