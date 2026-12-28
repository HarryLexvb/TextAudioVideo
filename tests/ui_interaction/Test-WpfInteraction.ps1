param([Parameter(Mandatory=$true)][string]$Executable,
      [Parameter(Mandatory=$true)][string]$FixtureDirectory)
$ErrorActionPreference = 'Stop'
trap { Write-Output $_.ScriptStackTrace; throw }
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$FixtureDirectory = (Resolve-Path -LiteralPath $FixtureDirectory).Path
$env:TAV_STATE_DIRECTORY = Join-Path $FixtureDirectory 'state'
$appPath = (Resolve-Path -LiteralPath $Executable).Path
$timer = [Diagnostics.Stopwatch]::StartNew()
# A visible window is intentional: this test exercises real desktop interaction.
$app = Start-Process -FilePath $appPath -PassThru
function Wait-Until([scriptblock]$Check, [int]$Seconds=30) {
    $deadline = [DateTime]::UtcNow.AddSeconds($Seconds)
    do {
        $value = & $Check
        if ($value) { return $value }
        Start-Sleep -Milliseconds 100
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'UI test deadline exceeded'
}
function Find-Id($Root, [string]$Id) {
    $condition = New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::AutomationIdProperty, $Id)
    return $Root.FindFirst([Windows.Automation.TreeScope]::Descendants, $condition)
}
function Click-Element($Element) {
    if (-not $Element) { throw 'Control not found' }
    $pattern = $Element.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern)
    $pattern.Invoke()
}
$ownedMedia = @()
try {
    $window = Wait-Until { $app.Refresh(); if ($app.MainWindowHandle -ne 0) { [Windows.Automation.AutomationElement]::FromHandle($app.MainWindowHandle) } }
    $windowMs = $timer.Elapsed.TotalMilliseconds
    $start = Wait-Until { $button = Find-Id $window 'StartQueue'; if ($button -and $button.Current.IsEnabled) { $button } }
    $app.Refresh()
    $memory = @{ working_set=$app.WorkingSet64; private_bytes=$app.PrivateMemorySize64 }
    $grid = Find-Id $window 'JobQueue'
    $rows = $grid.GetCurrentPattern([Windows.Automation.GridPattern]::Pattern).Current.RowCount
    if ($rows -ne 1000) { throw "Expected 1000 rows, got $rows" }
    $transform = $window.GetCurrentPattern([Windows.Automation.TransformPattern]::Pattern)
    $transform.Move(80,80); $transform.Resize(1100,720)
    $scroll = $grid.GetCurrentPattern([Windows.Automation.ScrollPattern]::Pattern)
    $scroll.SetScrollPercent(-1,100); $scroll.SetScrollPercent(-1,0)
    Click-Element $start
    $engine = Wait-Until { Get-CimInstance Win32_Process -Filter "ParentProcessId=$($app.Id)" | Where-Object Name -eq 'Synavelo.Engine.exe' | Select-Object -First 1 }
    $render = Wait-Until { Get-CimInstance Win32_Process -Filter "ParentProcessId=$($engine.ProcessId)" | Where-Object { $_.Name -eq 'ffmpeg.exe' -and $_.CommandLine -match '\-loop' } | Select-Object -First 1 }
    $ownedMedia += $render.ProcessId
    $interaction = [Diagnostics.Stopwatch]::StartNew()
    Click-Element (Find-Id $window 'SettingsNavigation')
    $dialog = Wait-Until { $window.FindFirst([Windows.Automation.TreeScope]::Children, (New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ControlTypeProperty, [Windows.Automation.ControlType]::Window))) }
    $dialogMs = $interaction.Elapsed.TotalMilliseconds
    $dialog.GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern).Close()
    $first = $grid.GetCurrentPattern([Windows.Automation.GridPattern]::Pattern).GetItem(0,0)
    $row = [Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($first)
    $row.GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern).Select()
    Click-Element (Find-Id $window 'CancelJob')
    Wait-Until { -not (Get-Process -Id $render.ProcessId -ErrorAction SilentlyContinue) } | Out-Null
    # Queue advances to second long job, then closing the REAL WPF window must stop it.
    $next = Wait-Until { Get-CimInstance Win32_Process -Filter "ParentProcessId=$($engine.ProcessId)" | Where-Object { $_.Name -eq 'ffmpeg.exe' -and $_.CommandLine -match '\-loop' } | Select-Object -First 1 }
    $ownedMedia += $next.ProcessId
    $window.GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern).Close()
    if (-not $app.WaitForExit(30000)) { throw 'Frontend shutdown timeout' }
    foreach ($identifier in (@($engine.ProcessId) + $ownedMedia)) {
        Wait-Until { -not (Get-Process -Id $identifier -ErrorAction SilentlyContinue) } 10 | Out-Null
    }
    [pscustomobject]@{ result='PASS'; time_to_window_ms=$windowMs; settings_during_render_ms=$dialogMs; rows=$rows; memory=$memory; orphan_processes=0 } | ConvertTo-Json -Depth 3
} finally {
    $app.Refresh()
    if (-not $app.HasExited) { $app.Kill(); $app.WaitForExit() }
    Remove-Item Env:TAV_STATE_DIRECTORY -ErrorAction SilentlyContinue
}
