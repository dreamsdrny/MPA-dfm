param([string]$Exe,[string]$Source,[string]$Out)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exePath = [IO.Path]::GetFullPath($Exe)
$outPath = [IO.Path]::GetFullPath($Out)
[IO.Directory]::CreateDirectory($outPath) | Out-Null
$oldAppData = $env:APPDATA
$env:APPDATA = [IO.Path]::Combine($outPath, 'profile')
$process = Start-Process -FilePath $exePath -ArgumentList @('"' + $Source + '"', '--kind', 'gerber') -PassThru -WorkingDirectory ([IO.Path]::GetDirectoryName($exePath))
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(180)
    $names = @()
    $found = $false
    while ([DateTime]::UtcNow -lt $deadline) {
        $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($process.Id)" | Select-Object -ExpandProperty ProcessId)
        $ids = @($process.Id) + $children
        $windows = [System.Windows.Automation.AutomationElement]::RootElement.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($window in $windows) {
            if ($ids -notcontains $window.Current.ProcessId) { continue }
            $elements = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
            $names = @($elements | ForEach-Object { $_.Current.Name })
            # ASCII match avoids Windows PowerShell 5.1 treating UTF-8 source
            # without BOM as ANSI. GERBER is assigned only by the done callback.
            if ($names | Where-Object { $_.StartsWith('GERBER') -and $_.Contains([IO.Path]::GetFileName($Source)) }) {
                $found = $true
                break
            }
        }
        if ($found) { break }
        Start-Sleep -Milliseconds 500
    }
    $record = @{ valid=$found; executable=$exePath; source=$Source; scope='actual signed EXE UI RAR import only, no manufacturing analysis'; labels=$names }
    [IO.File]::WriteAllText([IO.Path]::Combine($outPath,'packaged_rar.json'), ($record | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
    if (-not $found) { throw 'No completed RAR import label observed in packaged UI' }
    $record | ConvertTo-Json -Depth 5
} finally {
    $env:APPDATA = $oldAppData
    $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($process.Id)" | Select-Object -ExpandProperty ProcessId)
    foreach ($pidValue in $children) { Stop-Process -Id $pidValue -Force -ErrorAction SilentlyContinue }
    Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
}
