[CmdletBinding()]
param(
    [string]$RscriptPath,
    [switch]$OpenBrowser,
    [switch]$Help
)

if ($Help) {
    Write-Host @'
.\start.ps1 [-RscriptPath <path to Rscript.exe>] [-OpenBrowser]
Starts Plumber on 8001, FastAPI on 8000, and Vite on 5174. Logs are in .run/.
Rscript is discovered on PATH or under Program Files\R. RSCRIPT_PATH also works.
Use .\stop.ps1 to stop the services started by this launcher.
'@
    return
}

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\windows-stack.ps1')

try {
    Start-HelpDeskStack -RscriptPath $RscriptPath -OpenBrowser:$OpenBrowser
} catch {
    Write-Error $_.Exception.Message -ErrorAction Continue
    exit 1
}
