param([string]$RunDirectory)

$stackRoot = Split-Path -Parent $PSScriptRoot
$stackScript = $PSCommandPath
$defaultRunRoot = Join-Path $stackRoot '.run'

function Find-Rscript([string]$PathOverride) {
    if (-not $PathOverride) { $PathOverride = $env:RSCRIPT_PATH }
    if ($PathOverride) {
        if (-not (Test-Path -LiteralPath $PathOverride -PathType Leaf)) {
            throw 'Rscript path does not exist. Set -RscriptPath or RSCRIPT_PATH to your Rscript.exe.'
        }
        return (Resolve-Path -LiteralPath $PathOverride).ProviderPath
    }

    $command = Get-Command Rscript.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) { return $command.Source }

    $rHome = Join-Path $env:ProgramFiles 'R'
    $installations = Get-ChildItem -LiteralPath $rHome -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^R-\d+(\.\d+){1,3}$' } |
        Sort-Object { [version]$_.Name.Substring(2) } -Descending
    foreach ($installation in $installations) {
        $candidate = Join-Path $installation.FullName 'bin\Rscript.exe'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    throw 'Rscript was not found. Install R or run .\start.ps1 -RscriptPath "C:\path\to\Rscript.exe".'
}

function Get-RequiredApplication([string]$Name, [string]$InstallHint) {
    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $command) { throw "$Name was not found. $InstallHint" }
    return $command.Source
}

function Invoke-StackDependencyCheck([string]$Executable, [string[]]$Arguments, [string]$FailureMessage) {
    # Windows PowerShell can emit ErrorRecords for benign native stderr output.
    $ErrorActionPreference = 'Continue'
    $global:LASTEXITCODE = 1
    & $Executable @Arguments *> $null
    if ($LASTEXITCODE -ne 0) { throw $FailureMessage }
}

function Get-StackTools([string]$RscriptPath) {
    foreach ($directory in @('backend', 'frontend', 'ml-r')) {
        if (-not (Test-Path -LiteralPath (Join-Path $stackRoot $directory) -PathType Container)) {
            throw "Missing project directory $directory. Use the launcher from a complete checkout."
        }
    }
    foreach ($directory in @('backend', 'frontend')) {
        if (-not (Test-Path -LiteralPath (Join-Path $stackRoot "$directory\.env") -PathType Leaf)) {
            throw "Missing $directory/.env. Copy $directory/.env.example and fill in the project settings."
        }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $stackRoot 'frontend\node_modules\.bin\vite.cmd') -PathType Leaf)) {
        throw 'Frontend dependencies are missing. Run npm.cmd ci from frontend/.'
    }

    $null = Get-RequiredApplication 'node.exe' 'Install Node.js and reopen PowerShell.'
    $npm = Get-RequiredApplication 'npm.cmd' 'Install Node.js with npm and reopen PowerShell.'
    $uv = Get-RequiredApplication 'uv.exe' 'Install uv and reopen PowerShell.'
    $rscript = Find-Rscript $RscriptPath

    $backend = Join-Path $stackRoot 'backend'
    $venv = if ($env:UV_PROJECT_ENVIRONMENT) { $env:UV_PROJECT_ENVIRONMENT } else { '.venv' }
    if (-not [IO.Path]::IsPathRooted($venv)) { $venv = Join-Path $backend $venv }
    if (-not (Test-Path -LiteralPath (Join-Path $venv 'Scripts\python.exe') -PathType Leaf)) {
        throw 'The backend uv environment is missing. Run uv sync --locked from backend/.'
    }

    Push-Location -LiteralPath $backend
    try {
        Invoke-StackDependencyCheck $uv @('run', '--no-sync', '--locked', '--no-python-downloads', '--offline',
            'python', '-c', 'import dotenv, fastapi, httpx, psycopg, sqlalchemy, uvicorn') `
            'The backend uv environment could not run. Check that uv is executable and run uv sync --locked from backend/.'
    } finally { Pop-Location }

    Push-Location -LiteralPath (Join-Path $stackRoot 'ml-r')
    try {
        $check = "required <- c('plumber','stringi','Matrix','jsonlite'); quit(status=as.integer(!all(vapply(required, requireNamespace, logical(1), quietly=TRUE))))"
        Invoke-StackDependencyCheck $rscript @('-e', $check) `
            'R could not load the Plumber runtime packages (plumber, stringi, Matrix, jsonlite). Check Rscript and R_LIBS_USER, then follow ml-r/README.md.'
    } finally { Pop-Location }

    return @{ Npm = $npm; Uv = $uv; Rscript = $rscript }
}

function Get-StackServices($Ports) {
    @(
        @{ Name = 'Plumber'; Log = 'plumber'; Port = $Ports.Plumber; Url = "http://127.0.0.1:$($Ports.Plumber)/health" }
        @{ Name = 'FastAPI'; Log = 'backend'; Port = $Ports.Backend; Url = "http://127.0.0.1:$($Ports.Backend)/health" }
        @{ Name = 'Vite'; Log = 'frontend'; Port = $Ports.Frontend; Url = "http://localhost:$($Ports.Frontend)/login" }
    )
}

function Get-StackHealth($Service) {
    try {
        if ($Service.Name -eq 'Vite') {
            $page = Invoke-WebRequest -Uri $Service.Url -UseBasicParsing -TimeoutSec 2
            if ($page.StatusCode -eq 200 -and $page.Content -match 'id="root"' -and
                $page.Content -match '/@vite/client' -and $page.Content -match '/src/main.jsx') {
                $appUrl = [uri]::new([uri]$Service.Url, '/src/App.jsx')
                $app = Invoke-WebRequest -Uri $appUrl -UseBasicParsing -TimeoutSec 2
                if ($app.Content -match 'EmployeePortal' -and $app.Content -match 'TechnicianDashboard') { return 'ready' }
            }
        } else {
            $health = Invoke-RestMethod -Uri $Service.Url -TimeoutSec 2
            if ($Service.Name -eq 'FastAPI' -and $health.status -eq 'ok' -and
                $health.service -eq 'Intelligent IT Help Desk API') { return 'ready' }
            if ($Service.Name -eq 'Plumber' -and $health.status -eq 'ok' -and
                $health.PSObject.Properties['model_loaded']) {
                if ($health.model_loaded -eq $true) { return 'ready' }
                return 'model missing'
            }
        }
    } catch {
        # Connections can be refused while a service is starting.
    }
    return 'unavailable'
}

function Assert-StackPortsAvailable($Services) {
    $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    $conflicts = foreach ($service in $Services) {
        if ($listeners.Port -contains $service.Port) {
            $health = Get-StackHealth $service
            $description = if ($health -ne 'unavailable') { "$($service.Name) appears to be running there" } else { 'a process is already listening' }
            "Port $($service.Port) for $($service.Name) is occupied ($description)."
        }
    }
    if ($conflicts) {
        throw (($conflicts -join "`n") + "`nStop the existing services from their original terminals or use the instances already running. No ports were changed.")
    }
}

function Open-StackLock([string]$RunRoot) {
    $null = [IO.Directory]::CreateDirectory($RunRoot)
    try {
        return [IO.File]::Open((Join-Path $RunRoot 'control.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [IO.IOException] {
        throw 'Another help desk start or stop command is in progress. Wait for it to finish.'
    }
}

function Read-StackJson([string]$Path) {
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        return (Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json)
    }
}

function Write-StackJson([string]$Path, $Value) {
    # Publish complete state in one rename so the supervisor and callers share a consistent record.
    [IO.File]::WriteAllText("$Path.tmp", ($Value | ConvertTo-Json -Depth 5))
    [IO.File]::Move("$Path.tmp", $Path)
}

function Read-StackState([string]$RunRoot) {
    $state = Read-StackJson (Join-Path $RunRoot 'active.json')
    if ($state -and ($state.Id -notmatch '^[a-f0-9]{32}$' -or $state.ProcessId -notmatch '^[1-9]\d{0,9}$' -or
        $state.StartTicks -notmatch '^[1-9]\d{0,18}$')) {
        throw "Invalid help desk process record in $RunRoot\active.json. Check the running services before removing it."
    }
    return $state
}

function Get-StackSupervisor($State) {
    $process = Get-Process -Id ([int]$State.ProcessId) -ErrorAction SilentlyContinue
    if ($process -and -not $process.HasExited -and [string]$process.StartTime.ToUniversalTime().Ticks -eq $State.StartTicks) {
        return $process
    }
}

function Clear-StackState([string]$RunRoot, [string]$Directory) {
    foreach ($file in @('settings.json', 'settings.json.tmp', 'startup.json', 'startup.json.tmp', 'stop.request')) {
        Remove-Item -LiteralPath (Join-Path $Directory $file) -ErrorAction SilentlyContinue
    }
    foreach ($file in @('active.json', 'active.json.tmp')) {
        Remove-Item -LiteralPath (Join-Path $RunRoot $file) -ErrorAction SilentlyContinue
    }
}

function Request-StackStop([string]$Directory, $Supervisor) {
    if (-not $Supervisor -or $Supervisor.HasExited) { return }
    [IO.File]::WriteAllText((Join-Path $Directory 'stop.request'), '')
    if (-not $Supervisor.WaitForExit(20000)) {
        throw "The help desk supervisor is still stopping. Retry .\stop.ps1. Logs are in $Directory."
    }
}

function Start-HelpDeskStack {
    param(
        [string]$RscriptPath,
        [switch]$OpenBrowser,
        [string]$RunRoot = $defaultRunRoot,
        $Ports = @{ Plumber = 8001; Backend = 8000; Frontend = 5174 }
    )
    $lock = Open-StackLock $RunRoot
    $supervisor = $null
    $directory = $null
    $ready = $false
    try {
        $state = Read-StackState $RunRoot
        if ($state) {
            if (Get-StackSupervisor $state) { throw 'The help desk launcher already has a running stack. Use .\stop.ps1 before starting another.' }
            Clear-StackState $RunRoot (Join-Path $RunRoot $state.Id)
        }
        $tools = Get-StackTools $RscriptPath
        $services = Get-StackServices $Ports
        Assert-StackPortsAvailable $services

        $runId = [guid]::NewGuid().ToString('N')
        $directory = Join-Path $RunRoot $runId
        $null = [IO.Directory]::CreateDirectory($directory)
        Write-StackJson (Join-Path $directory 'settings.json') @{ Tools = $tools; Ports = $Ports }
        $shell = (Get-Process -Id $PID).Path
        $arguments = '-NoLogo -NoProfile -NonInteractive -File "{0}" -RunDirectory "{1}"' -f $stackScript, $directory
        $supervisor = Start-Process -FilePath $shell -ArgumentList $arguments -WorkingDirectory $stackRoot -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $directory 'launcher.log') `
            -RedirectStandardError (Join-Path $directory 'launcher.error.log') -PassThru
        Write-StackJson (Join-Path $RunRoot 'active.json') @{
            Id = $runId; ProcessId = $supervisor.Id; StartTicks = [string]$supervisor.StartTime.ToUniversalTime().Ticks
        }

        Write-Host "Starting Plumber, FastAPI, and Vite. Logs: $directory"
        $deadline = [DateTime]::UtcNow.AddSeconds(175)
        do {
            $status = Read-StackJson (Join-Path $directory 'startup.json')
            if ($status) {
                if ($status.Error) { throw "$($status.Error) See the logs in $directory." }
                $ready = $true
                break
            }
            if ($supervisor.HasExited) { throw "The launcher exited during startup. See launcher.error.log in $directory." }
            Start-Sleep -Milliseconds 250
        } while ([DateTime]::UtcNow -lt $deadline)
        if (-not $ready) { throw "Startup timed out. See the logs in $directory." }

        Write-Host "Frontend       http://localhost:$($Ports.Frontend)/login"
        Write-Host "FastAPI        http://127.0.0.1:$($Ports.Backend)"
        Write-Host "FastAPI docs   http://127.0.0.1:$($Ports.Backend)/docs"
        Write-Host "Plumber        http://127.0.0.1:$($Ports.Plumber)"
        Write-Host "Plumber docs   http://127.0.0.1:$($Ports.Plumber)/__docs__/"
        Write-Host 'Use .\stop.ps1 to stop the stack.'
        if ($OpenBrowser) { Start-Process "http://localhost:$($Ports.Frontend)/login" }
    } finally {
        try {
            if (-not $ready -and $directory) {
                Request-StackStop $directory $supervisor
                Clear-StackState $RunRoot $directory
            }
        } finally { $lock.Dispose() }
    }
}

function Stop-HelpDeskStack([string]$RunRoot = $defaultRunRoot) {
    if (-not (Test-Path -LiteralPath $RunRoot -PathType Container)) { Write-Host 'No help desk stack is tracked.'; return }
    $lock = Open-StackLock $RunRoot
    try {
        $state = Read-StackState $RunRoot
        if (-not $state) { Write-Host 'No help desk stack is tracked.'; return }
        $directory = Join-Path $RunRoot $state.Id
        $supervisor = Get-StackSupervisor $state
        if ($supervisor) {
            Request-StackStop $directory $supervisor
            Write-Host 'Stopped the tracked Vite, FastAPI, and Plumber services.'
        } else {
            Write-Host 'Cleared a stale help desk process record.'
        }
        Clear-StackState $RunRoot $directory
        Write-Host "Logs: $directory"
    } finally { $lock.Dispose() }
}

function New-StackJob {
    # A Windows job owns the supervisor and its descendants, including Uvicorn reload workers.
    # The handle is non-inheritable and closing it also cleans up after a supervisor crash.
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

public static class HelpDeskStackJob
{
    [StructLayout(LayoutKind.Sequential)]
    struct BasicLimits
    {
        public long ProcessTime, JobTime;
        public uint Flags;
        public UIntPtr MinWorkingSet, MaxWorkingSet;
        public uint ActiveProcesses;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct ExtendedLimits
    {
        public BasicLimits Basic;
        public ulong ReadOperations, WriteOperations, OtherOperations, ReadBytes, WriteBytes, OtherBytes;
        public UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    static extern IntPtr CreateJobObject(IntPtr attributes, string name);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetInformationJobObject(IntPtr job, int informationClass, ref ExtendedLimits limits, int length);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll")]
    static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll")]
    public static extern bool CloseHandle(IntPtr handle);

    public static IntPtr Open()
    {
        IntPtr job = CreateJobObject(IntPtr.Zero, null);
        if (job == IntPtr.Zero) throw new Win32Exception();
        var limits = new ExtendedLimits();
        limits.Basic.Flags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if (SetInformationJobObject(job, 9, ref limits, Marshal.SizeOf(typeof(ExtendedLimits))) &&
            AssignProcessToJobObject(job, GetCurrentProcess())) return job;
        var error = new Win32Exception();
        CloseHandle(job);
        throw error;
    }
}
'@
    return [HelpDeskStackJob]::Open()
}

function Start-StackChild([string]$Executable, [string]$Arguments, [string]$Folder, [string]$LogName) {
    Start-Process -FilePath $Executable -ArgumentList $Arguments -WorkingDirectory (Join-Path $stackRoot $Folder) `
        -WindowStyle Hidden -RedirectStandardOutput (Join-Path $RunDirectory "$LogName.log") `
        -RedirectStandardError (Join-Path $RunDirectory "$LogName.error.log") -PassThru
}

function Wait-StackService($Service, $Process, [string]$StopFile) {
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    do {
        if (Test-Path -LiteralPath $StopFile) { throw 'Startup was stopped.' }
        if ($Process.HasExited) { throw "$($Service.Name) exited during startup." }
        $health = Get-StackHealth $Service
        if ($health -eq 'ready' -and -not $Process.HasExited) { return }
        if ($health -eq 'model missing') { throw 'Plumber could not load the configured classifier. Check MODEL_PATH and the existing model artifact.' }
        Start-Sleep -Milliseconds 300
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "$($Service.Name) did not become ready on port $($Service.Port)."
}

function Invoke-StackSupervisor {
    $ErrorActionPreference = 'Stop'
    $stopFile = Join-Path $RunDirectory 'stop.request'
    $startup = Join-Path $RunDirectory 'startup.json'
    $job = [IntPtr]::Zero
    try {
        # Wait for the caller to publish its process record before launching any services.
        $record = Join-Path (Split-Path -Parent $RunDirectory) 'active.json'
        $deadline = [DateTime]::UtcNow.AddSeconds(10)
        do {
            if (Test-Path -LiteralPath $stopFile) { return }
            $state = Read-StackJson $record
            if ($state -and $state.ProcessId -eq $PID -and $state.Id -eq (Split-Path -Leaf $RunDirectory)) { break }
            Start-Sleep -Milliseconds 100
        } while ([DateTime]::UtcNow -lt $deadline)
        if (-not $state -or $state.ProcessId -ne $PID) { throw 'The startup command could not register its supervisor.' }

        $job = New-StackJob
        $settings = Read-StackJson (Join-Path $RunDirectory 'settings.json')
        $services = Get-StackServices $settings.Ports
        $env:ML_HOST = '127.0.0.1'
        $env:ML_PORT = [string]$settings.Ports.Plumber
        $uvArguments = 'run --no-sync --locked --no-python-downloads --offline'

        $plumber = Start-StackChild $settings.Tools.Rscript 'run.R' 'ml-r' 'plumber'
        Wait-StackService $services[0] $plumber $stopFile
        $backend = Start-StackChild $settings.Tools.Uv `
            "$uvArguments uvicorn main:app --reload --env-file .env --host 127.0.0.1 --port $($settings.Ports.Backend)" 'backend' 'backend'
        Wait-StackService $services[1] $backend $stopFile

        $probe = "from app.services.classifier import classify_ticket; print('Classifier prediction received.' if classify_ticket('Shared file service unavailable', 'Employees cannot access shared files on the shared drive.') is not None else 'Classifier prediction unavailable.')"
        $probeArgs = '{0} --env-file .env python -c "{1}"' -f $uvArguments, $probe
        $probeProcess = Start-StackChild $settings.Tools.Uv $probeArgs 'backend' 'classifier-check'
        $probeLog = Join-Path $RunDirectory 'classifier-check.log'
        if (-not $probeProcess.WaitForExit(10000) -or -not (Select-String -LiteralPath $probeLog -SimpleMatch 'Classifier prediction received.' -Quiet)) {
            throw 'The backend could not get a prediction from Plumber. Check ML_SERVICE_URL and the classifier-check logs.'
        }

        $origin = "http://localhost:$($settings.Ports.Frontend)"
        try {
            $preflight = Invoke-WebRequest -UseBasicParsing -Method Options -TimeoutSec 3 `
                -Uri "http://127.0.0.1:$($settings.Ports.Backend)/auth/me" `
                -Headers @{ Origin = $origin; 'Access-Control-Request-Method' = 'GET'; 'Access-Control-Request-Headers' = 'authorization' }
            if ($preflight.Headers['Access-Control-Allow-Origin'] -ne $origin) { throw 'Origin was rejected.' }
        } catch { throw "FastAPI rejected browser requests from $origin. Add this exact origin to FRONTEND_URL in backend/.env." }

        $npmArguments = '/d /s /c ""{0}" run dev -- --host localhost --port {1} --strictPort"' -f $settings.Tools.Npm, $settings.Ports.Frontend
        $frontend = Start-StackChild $env:ComSpec $npmArguments 'frontend' 'frontend'
        Wait-StackService $services[2] $frontend $stopFile
        Write-StackJson $startup @{ Pids = @{ Plumber = $plumber.Id; Backend = $backend.Id; Frontend = $frontend.Id } }

        while (-not (Test-Path -LiteralPath $stopFile)) {
            foreach ($process in @($plumber, $backend, $frontend)) {
                if ($process.HasExited) { throw "A help desk service exited. Check the service logs in $RunDirectory." }
            }
            Start-Sleep -Milliseconds 500
        }
    } catch {
        if (-not (Test-Path -LiteralPath $startup)) { Write-StackJson $startup @{ Error = $_.Exception.Message } }
        Write-Error $_.Exception.Message -ErrorAction Continue
    } finally {
        if ($job -ne [IntPtr]::Zero) { [HelpDeskStackJob]::CloseHandle($job) | Out-Null }
    }
}

if ($RunDirectory) { Invoke-StackSupervisor }
