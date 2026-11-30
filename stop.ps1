[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\windows-stack.ps1')

try {
    Stop-HelpDeskStack
} catch {
    Write-Error $_.Exception.Message -ErrorAction Continue
    exit 1
}
