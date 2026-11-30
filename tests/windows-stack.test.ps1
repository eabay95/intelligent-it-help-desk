$ErrorActionPreference = 'Stop'
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'scripts\windows-stack.ps1')

function Assert-Condition($Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

function Assert-Rejected([scriptblock]$Action, [string]$Expected) {
    try { & $Action } catch {
        if ($_.Exception.Message -like "*$Expected*") { return }
        throw
    }
    throw "Expected the launcher to reject $Expected."
}

function Open-TestListener([switch]$PlumberPort) {
    for ($attempt = 0; $attempt -lt 32; $attempt++) {
        # Plumber accepts explicit ports from 1024 through 49151.
        $port = if ($PlumberPort) { Get-Random -Minimum 18000 -Maximum 49000 } else { 0 }
        $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
        try {
            $listener.Start()
            return $listener
        } catch [Net.Sockets.SocketException] {
            $listener.Stop()
        }
    }
    throw 'Could not reserve a loopback port for the isolated test.'
}

function Assert-PortsReleased($Ports) {
    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    do {
        $listening = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
        $occupied = @($Ports.Values | Where-Object { $listening -contains $_ })
        if (-not $occupied) { return }
        Start-Sleep -Milliseconds 150
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Test service ports remained open: $occupied."
}

$testRoot = Join-Path $defaultRunRoot ('test-' + [guid]::NewGuid().ToString('N'))
$variables = @('ML_SERVICE_URL', 'FRONTEND_URL', 'VITE_API_BASE_URL', 'SMTP_HOST', 'MODEL_PATH')
$previous = @{}
foreach ($variable in $variables) { $previous[$variable] = [Environment]::GetEnvironmentVariable($variable) }
$envFiles = @('backend\.env', 'frontend\.env') | ForEach-Object { Join-Path $stackRoot $_ }
$before = (Get-FileHash -LiteralPath $envFiles).Hash
$unrelated = Open-TestListener
$reserved = @(Open-TestListener -PlumberPort; Open-TestListener; Open-TestListener)
$ports = @{ Plumber = $reserved[0].LocalEndpoint.Port; Backend = $reserved[1].LocalEndpoint.Port; Frontend = $reserved[2].LocalEndpoint.Port }

try {
    $env:ML_SERVICE_URL = "http://127.0.0.1:$($ports.Plumber)"
    $env:FRONTEND_URL = "http://localhost:$($ports.Frontend)"
    $env:VITE_API_BASE_URL = "http://127.0.0.1:$($ports.Backend)"
    $env:SMTP_HOST = ' '

    Assert-Rejected { Find-Rscript (Join-Path $testRoot 'missing-Rscript.exe') } 'Rscript path does not exist'
    Assert-Rejected { Assert-StackPortsAvailable (Get-StackServices $ports) } "Port $($ports.Plumber)"
    foreach ($listener in $reserved) { $listener.Stop() }

    # Use an outside working directory and the same launcher used by start.ps1.
    Push-Location -LiteralPath ([IO.Path]::GetTempPath())
    try {
        Start-HelpDeskStack -RunRoot $testRoot -Ports $ports
    } finally { Pop-Location }

    $state = Read-StackState $testRoot
    $directory = Join-Path $testRoot $state.Id
    $status = Read-StackJson (Join-Path $directory 'startup.json')
    Assert-Condition (@($status.Pids.PSObject.Properties).Count -eq 3) 'Expected three service process IDs.'
    foreach ($service in (Get-StackServices $ports)) {
        Assert-Condition ((Get-StackHealth $service) -eq 'ready') "$($service.Name) did not pass its health check."
    }
    Assert-Rejected { Start-HelpDeskStack -RunRoot $testRoot -Ports $ports } 'already has a running stack'

    Stop-HelpDeskStack -RunRoot $testRoot
    Assert-PortsReleased $ports
    Assert-Condition ($unrelated.Server.IsBound) 'An unrelated listener was stopped.'
    Assert-Condition (-not (Test-Path -LiteralPath (Join-Path $testRoot 'active.json'))) 'Active state remained after stop.'

    $staleId = [guid]::NewGuid().ToString('N')
    Write-StackJson (Join-Path $testRoot 'active.json') @{ Id = $staleId; ProcessId = $PID; StartTicks = '1' }
    Stop-HelpDeskStack -RunRoot $testRoot
    Assert-Condition (-not (Test-Path -LiteralPath (Join-Path $testRoot 'active.json'))) 'Stale state was not cleared.'

    $env:MODEL_PATH = 'models/missing-stack-test-model.rds'
    Assert-Rejected { Start-HelpDeskStack -RunRoot $testRoot -Ports $ports } 'could not load the configured classifier'
    Assert-PortsReleased $ports
    Assert-Condition (-not (Test-Path -LiteralPath (Join-Path $testRoot 'active.json'))) 'Failed startup left active state.'

    [Environment]::SetEnvironmentVariable('MODEL_PATH', $previous['MODEL_PATH'], 'Process')
    $env:FRONTEND_URL = "http://127.0.0.1:$($ports.Frontend)"
    Assert-Rejected { Start-HelpDeskStack -RunRoot $testRoot -Ports $ports } 'FastAPI rejected browser requests'
    Assert-PortsReleased $ports
    Assert-Condition ($unrelated.Server.IsBound) 'An unrelated listener was stopped during startup cleanup.'

    $after = (Get-FileHash -LiteralPath $envFiles).Hash
    Assert-Condition (($before -join ',') -eq ($after -join ',')) 'An environment file changed during the test.'
    Write-Host 'Windows startup, conflict, readiness, shutdown, stale-PID, and failed-start cleanup checks passed.'
} finally {
    try { Stop-HelpDeskStack -RunRoot $testRoot } finally {
        foreach ($variable in $variables) { [Environment]::SetEnvironmentVariable($variable, $previous[$variable], 'Process') }
        foreach ($listener in $reserved) { $listener.Stop() }
        $unrelated.Stop()
    }
}
