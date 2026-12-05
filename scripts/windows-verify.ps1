param(
    [ValidateRange(2, 1440)][int]$Minutes = 120,
    [string]$ReportDirectory = "$env:LOCALAPPDATA\TDS Macro\verification",
    [switch]$SkipEndurance
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path $PSScriptRoot -Parent
$Python = Join-Path $Root 'python\python.exe'
if (!(Test-Path $Python)) { throw 'Run this script from an extracted portable package.' }
New-Item -ItemType Directory -Force -Path $ReportDirectory | Out-Null
$ReportDirectory = (Resolve-Path $ReportDirectory).Path
Push-Location $Root
try {
    $env:PYTHONPATH = $Root
    Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber, OSArchitecture |
        ConvertTo-Json | Set-Content (Join-Path $ReportDirectory 'windows.json')
    function Run-Check($Name, $Arguments) {
        $Log = Join-Path $ReportDirectory "$Name.txt"
        & $Python 'scripts/verify-command.py' $Log @Arguments
        $Status = $LASTEXITCODE
        if (Test-Path $Log) { Get-Content -Encoding UTF8 $Log }
        if ($Status -ne 0) {
            Write-Host "$Name failed ($Status). See $Log."
            exit $Status
        }
    }
    Run-Check 'unit' @('-m','unittest','discover','-s','tests','-v')
    Run-Check 'desktop' @('scripts/desktop-smoke.py','--screenshots',(Join-Path $ReportDirectory 'screenshots'))
    Run-Check 'foreground-loss' @('scripts/desktop-smoke.py','--focus-loss','--expected','Faulted')
    Run-Check 'pause-resume' @('scripts/desktop-smoke.py','--pause-resume')
    Run-Check 'independent-stop' @('scripts/desktop-smoke.py','--stop')
    Run-Check 'recording-editor' @('scripts/ui-workflows.py')
    if (!$SkipEndurance) {
        Run-Check 'endurance' @('scripts/desktop-soak.py','--seconds',($Minutes * 60),
            '--report',(Join-Path $ReportDirectory 'native-endurance.json'))
    }
} finally {
    Pop-Location
}
