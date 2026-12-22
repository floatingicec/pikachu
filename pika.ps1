<#
.SYNOPSIS
    Pika - Unified CLI for Pikachu Quantitative Platform Dashboard (Plotly Dash standard).
.DESCRIPTION
    Manages the official Plotly Dash dashboard service on port 8050.
    Streamlit has been decommissioned in favor of the unified Plotly Dash platform.
.EXAMPLE
    pika                 # Starts Dash (default)
    pika status          # Checks health, PID, and boot_id of Dash UI
    pika dash            # Starts Dash dashboard (port 8050)
    pika stop            # Stops Dash and verifies port 8050 is released
    pika restart         # Stops Dash, launches fresh process, and verifies new boot_id
    pika logs            # Displays recent stdout/stderr logs
#>

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Command = "dash",

    [Parameter(Position = 1)]
    [string]$Target = "dash",

    [int]$Lines = 30
)

$ErrorActionPreference = "Continue"

# 1. Resolve Project Root (prefer the clone containing this pika.ps1)
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if ($ScriptDir -and (Test-Path "$ScriptDir\pikachu_dash.py")) {
    $ProjectRoot = $ScriptDir
} elseif (Test-Path "C:\PythonN\pikachu_dash.py") {
    $ProjectRoot = "C:\PythonN"
} elseif (Test-Path "U:\PythonN\pikachu_dash.py") {
    $ProjectRoot = "U:\PythonN"
} else {
    $ProjectRoot = (Get-Location).Path
}

# 2. Resolve Python Runtime (Local SSD conda env for high-speed module imports)
function Get-PythonInterpreter {
    if ($env:PIKA_PYTHON -and (Test-Path $env:PIKA_PYTHON)) {
        return $env:PIKA_PYTHON
    }
    if (Test-Path "C:\Users\carso\anaconda3\envs\antig\python.exe") {
        return "C:\Users\carso\anaconda3\envs\antig\python.exe"
    }
    if ($env:VIRTUAL_ENV -and (Test-Path "$env:VIRTUAL_ENV\Scripts\python.exe")) {
        return "$env:VIRTUAL_ENV\Scripts\python.exe"
    }
    if (Test-Path "$ProjectRoot\.venv312\Scripts\python.exe") {
        return "$ProjectRoot\.venv312\Scripts\python.exe"
    }
    $sysPy = Get-Command python -ErrorAction SilentlyContinue
    if ($sysPy) {
        return $sysPy.Source
    }
    throw "Could not locate a valid Python interpreter in C:\Users\carso\anaconda3\envs\antig or virtualenv."
}

# 3. Load Environment Variables from .env
function Load-EnvFile {
    $envPath = Join-Path $ProjectRoot ".env"
    if (Test-Path $envPath) {
        Get-Content $envPath | ForEach-Object {
            $line = $_.Trim()
            if ($line -and -not $line.StartsWith("#") -and ($line -match "^([^=]+)=(.*)$")) {
                $k = $matches[1].Trim()
                $v = $matches[2].Trim().Trim('"').Trim("'")
                if (-not [Environment]::GetEnvironmentVariable($k, "Process")) {
                    [Environment]::SetEnvironmentVariable($k, $v, "Process")
                }
            }
        }
    }
}

# 4. Health & Boot-ID Probe (/healthz with fallback to /)
function Get-HealthInfo([int]$Port = 8050, [int]$TimeoutSec = 2) {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/healthz?_=$([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds())" -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
        $pidVal = $null
        $bootVal = ""
        try {
            $json = $resp.Content | ConvertFrom-Json
            if ($json.pid) { $pidVal = [int]$json.pid }
            if ($json.boot_id) { $bootVal = [string]$json.boot_id }
        } catch {}
        return [PSCustomObject]@{
            Online     = $true
            StatusCode = [int]$resp.StatusCode
            Pid        = $pidVal
            BootId     = $bootVal
        }
    } catch {
        try {
            $resp2 = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/" -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
            return [PSCustomObject]@{
                Online     = $true
                StatusCode = [int]$resp2.StatusCode
                Pid        = $null
                BootId     = ""
            }
        } catch {
            return [PSCustomObject]@{
                Online     = $false
                StatusCode = 0
                Pid        = $null
                BootId     = ""
            }
        }
    }
}

function Test-PortListening([int]$Port = 8050) {
    $tcp = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($tcp) { return $true }
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne(300, $false)
        if ($connected) {
            try { $client.EndConnect($iar) } catch {}
        }
        $client.Close()
        return [bool]$connected
    } catch {
        return $false
    }
}

# 5. Find Running Processes by Port, PID file, /healthz, or Command Line
function Get-DashboardProcesses([string]$Name = "dash") {
    $pids = @()
    $pidFile = Join-Path $ProjectRoot ".pika.pid"
    if (Test-Path $pidFile) {
        $savedPids = Get-Content $pidFile -ErrorAction SilentlyContinue | Where-Object { $_ -match '^\d+$' }
        if ($savedPids) {
            $savedPid = [int]($savedPids | Select-Object -First 1)
            $p = Get-Process -Id $savedPid -ErrorAction SilentlyContinue
            if ($p -and $p.ProcessName -match "^python") {
                $pids += $savedPid
            } else {
                Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
            }
        }
    }
    $tcp = Get-NetTCPConnection -LocalPort 8050 -State Listen -ErrorAction SilentlyContinue
    if ($tcp) {
        $pids += ($tcp | Select-Object -ExpandProperty OwningProcess)
    }
    $h = Get-HealthInfo 8050 1
    if ($h.Online -and $h.Pid) {
        $pids += [int]$h.Pid
    }
    $procs = Get-CimInstance Win32_Process -Filter "name = 'python.exe' or name = 'pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -match "run_dash\.py|pikachu_dash\.py|dash_app[/\\]app\.py" -and
            $_.CommandLine -notmatch "restart_runner\.py"
        }
    if ($procs) {
        $pids += ($procs | Select-Object -ExpandProperty ProcessId)
    }
    return @($pids | Select-Object -Unique | Where-Object { $_ -gt 0 -and $_ -ne $PID })
}

# 6. Lock-Safe Log Path Resolver (prevents SMB handle locks from aborting launch)
function Resolve-WritableLogPath([string]$PreferredPath) {
    for ($attempt = 0; $attempt -lt 3; $attempt++) {
        try {
            $fs = [System.IO.File]::Open($PreferredPath, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write, [System.IO.FileShare]::ReadWrite)
            $fs.Close()
            return $PreferredPath
        } catch {
            Start-Sleep -Milliseconds 400
        }
    }
    $dir = Split-Path -Parent $PreferredPath
    $stem = [System.IO.Path]::GetFileNameWithoutExtension($PreferredPath)
    $ext = [System.IO.Path]::GetExtension($PreferredPath)
    $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
    $fallback = Join-Path $dir "${stem}_${stamp}${ext}"
    Write-Host "[WARN] Log file locked ($PreferredPath); redirecting to $fallback" -ForegroundColor Yellow
    return $fallback
}

# 7. Direct Interactive-Session Background Launcher (no WMI / no cmd.exe wrapper)
function Start-DaemonProcess([string]$Executable, [string[]]$ArgumentList, [string]$WorkDir, [string]$OutLog, [string]$ErrLog) {
    $safeOut = Resolve-WritableLogPath $OutLog
    $safeErr = Resolve-WritableLogPath $ErrLog
    $proc = Start-Process -FilePath $Executable `
                          -ArgumentList $ArgumentList `
                          -WorkingDirectory $WorkDir `
                          -RedirectStandardOutput $safeOut `
                          -RedirectStandardError $safeErr `
                          -WindowStyle Hidden `
                          -PassThru
    return [PSCustomObject]@{
        Pid    = $proc.Id
        OutLog = $safeOut
        ErrLog = $safeErr
    }
}

# 8. Status Command
function Show-Status {
    Write-Host "`n=== Pikachu Quantitative Platform Status ===" -ForegroundColor Cyan
    Write-Host "Project Root : $ProjectRoot"
    $py = Get-PythonInterpreter
    Write-Host "Python Env   : $py`n"

    $dashPids = Get-DashboardProcesses "dash"
    $dashHealth = Get-HealthInfo 8050 2
    if ($dashHealth.Online) {
        $pidStr = if ($dashHealth.Pid) { "$($dashHealth.Pid)" } elseif ($dashPids.Count -gt 0) { $dashPids -join ", " } else { "Active" }
        Write-Host " [ONLINE] Dash UI" -ForegroundColor Green
        Write-Host "          URL     : http://localhost:8050"
        Write-Host "          PID     : $pidStr"
        if ($dashHealth.BootId) {
            Write-Host "          Boot ID : $($dashHealth.BootId)"
        }
        Write-Host "          HTTP    : $($dashHealth.StatusCode) OK"
    } elseif ($dashPids.Count -gt 0) {
        Write-Host " [WARMING UP] Dash UI" -ForegroundColor Yellow
        Write-Host "          PID     : $($dashPids -join ', ')"
        Write-Host "          Status  : Initializing modules / opening port 8050..."
    } else {
        Write-Host " [STOPPED] Dash UI (port 8050 is inactive)" -ForegroundColor Gray
    }

    Write-Host ""
}

# 9. Stop Process (returns $true only when port 8050 is genuinely released)
function Stop-Target([string]$Name = "dash") {
    $pids = Get-DashboardProcesses $Name
    if ($pids.Count -eq 0 -and -not (Test-PortListening 8050)) {
        Write-Host "No active Dash process found." -ForegroundColor Gray
        $pidFile = Join-Path $ProjectRoot ".pika.pid"
        if (Test-Path $pidFile) { Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue }
        return $true
    }

    $allPidsToKill = [System.Collections.Generic.HashSet[int]]::new()
    foreach ($p in $pids) {
        $null = $allPidsToKill.Add([int]$p)
        $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $p" -ErrorAction SilentlyContinue
        foreach ($c in $children) {
            if ($c.ProcessId -and $c.ProcessId -ne $PID) {
                $null = $allPidsToKill.Add([int]$c.ProcessId)
            }
        }
    }

    foreach ($procId in $allPidsToKill) {
        $procExists = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($procExists) {
            try {
                $tk = Start-Process -FilePath "taskkill.exe" -ArgumentList "/PID $procId /T /F" -NoNewWindow -Wait -PassThru -ErrorAction SilentlyContinue
                if ($tk.ExitCode -eq 0) {
                    Write-Host "Stopped Dash process (PID: $procId)." -ForegroundColor Green
                } else {
                    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
                    Write-Host "Stopped Dash process (PID: $procId)." -ForegroundColor Green
                }
            } catch {
                Write-Host "Could not stop PID $procId : $_" -ForegroundColor Red
            }
        }
    }

    $pidFile = Join-Path $ProjectRoot ".pika.pid"
    if (Test-Path $pidFile) { Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue }

    # Wait up to 12 seconds for BOTH processes and port 8050 to release
    for ($i = 0; $i -lt 24; $i++) {
        $remaining = Get-DashboardProcesses $Name
        $listening = Test-PortListening 8050
        if ($remaining.Count -eq 0 -and -not $listening) {
            return $true
        }
        Start-Sleep -Milliseconds 500
    }

    $still = Get-DashboardProcesses $Name
    Write-Host "[ERROR] Port 8050 is still occupied after stopping (PIDs: $($still -join ', '))." -ForegroundColor Red
    Write-Host "        The existing process may be running in an elevated terminal; close it there and re-run 'pika restart'." -ForegroundColor Yellow
    return $false
}

# 10. Start Dash (verifies fresh boot_id when called from restart)
function Start-Dash([string]$PreviousBootId = "", [int]$PreviousPid = 0) {
    $existing = Get-DashboardProcesses "dash"
    $health = Get-HealthInfo 8050 1
    if ($health.Online -or (Test-PortListening 8050)) {
        Write-Host "[ALREADY RUNNING] Dash is already active on http://localhost:8050 (PID: $($existing -join ', '))." -ForegroundColor Yellow
        Write-Host "Use 'pika restart' to reload." -ForegroundColor Gray
        return $false
    }

    $python = Get-PythonInterpreter
    Load-EnvFile
    $outLog = Join-Path $ProjectRoot "dash_out.log"
    $errLog = Join-Path $ProjectRoot "dash_err.log"

    Write-Host "Starting Pikachu Dash dashboard on http://localhost:8050..." -ForegroundColor Cyan
    $runScript = Join-Path $ProjectRoot "pikachu_dash.py"
    $launched = Start-DaemonProcess -Executable $python -ArgumentList @("-u", $runScript) -WorkDir $ProjectRoot -OutLog $outLog -ErrLog $errLog

    $pidFile = Join-Path $ProjectRoot ".pika.pid"
    Set-Content -Path $pidFile -Value $launched.Pid -Encoding Ascii

    Write-Host "Daemon launched (PID: $($launched.Pid)). Waiting for fresh WSGI boot..." -ForegroundColor Gray

    # Poll /healthz up to 60 seconds (accommodates 52-tab SMB cold start)
    $readyInfo = $null
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        $h = Get-HealthInfo 8050 2
        if ($h.Online) {
            $sameOldBoot = ($PreviousBootId -and $h.BootId -and $h.BootId -eq $PreviousBootId)
            $sameOldPid = ($PreviousPid -gt 0 -and $h.Pid -and $h.Pid -eq $PreviousPid)
            if (-not $sameOldBoot -and -not $sameOldPid) {
                $readyInfo = $h
                break
            }
        }
        $procAlive = Get-Process -Id $launched.Pid -ErrorAction SilentlyContinue
        if ($i -gt 4 -and -not $procAlive) {
            Write-Host "[ERROR] Dash process (PID: $($launched.Pid)) exited unexpectedly." -ForegroundColor Red
            if (Test-Path $launched.ErrLog) {
                Write-Host "Recent errors from $($launched.ErrLog):" -ForegroundColor Red
                Get-Content $launched.ErrLog -Tail 20 | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
            }
            return $false
        }
    }

    if ($readyInfo) {
        $livePid = if ($readyInfo.Pid) { $readyInfo.Pid } else { $launched.Pid }
        $bootSuffix = if ($readyInfo.BootId) { ", boot_id: $($readyInfo.BootId)" } else { "" }
        Write-Host "[SUCCESS] Dash UI is live at http://localhost:8050 (PID: $livePid$bootSuffix)" -ForegroundColor Green
        return $true
    } else {
        Write-Host "[WARN] Dash process (PID: $($launched.Pid)) did not answer /healthz within 60s. Check 'pika status' or 'pika logs'." -ForegroundColor Yellow
        return $false
    }
}

# 11. Show Logs
function Show-Logs([int]$TailCount = 30) {
    $out = Join-Path $ProjectRoot "dash_out.log"
    $err = Join-Path $ProjectRoot "dash_err.log"
    Write-Host "=== Dash Standard Output ($out) ===" -ForegroundColor Cyan
    if (Test-Path $out) { Get-Content $out -Tail $TailCount } else { Write-Host "(File does not exist)" -ForegroundColor Gray }
    Write-Host "`n=== Dash Standard Error ($err) ===" -ForegroundColor Yellow
    if (Test-Path $err) { Get-Content $err -Tail $TailCount } else { Write-Host "(File does not exist)" -ForegroundColor Gray }
}

function Show-StreamlitRetiredNotice {
    Write-Host "[RETIRED] Streamlit has been decommissioned in favor of Plotly Dash. Unified dashboard is active on http://localhost:8050." -ForegroundColor Yellow
}

# 12. Command Dispatcher
switch ($Command.ToLower()) {
    "status" {
        Show-Status
    }
    "dash" {
        $null = Start-Dash
    }
    "streamlit" {
        Show-StreamlitRetiredNotice
    }
    "both" {
        Show-StreamlitRetiredNotice
        $null = Start-Dash
    }
    "start" {
        if ($Target -eq "streamlit") { Show-StreamlitRetiredNotice }
        elseif ($Target -eq "both") { Show-StreamlitRetiredNotice; $null = Start-Dash }
        else { $null = Start-Dash }
    }
    "stop" {
        if ($Target -eq "streamlit") {
            Show-StreamlitRetiredNotice
        } else {
            $null = Stop-Target "dash"
        }
    }
    "restart" {
        if ($Target -eq "streamlit") {
            Show-StreamlitRetiredNotice
        } else {
            Write-Host "Restarting Pikachu Dash dashboard..." -ForegroundColor Cyan
            $before = Get-HealthInfo 8050 2
            $oldBoot = if ($before.BootId) { $before.BootId } else { "" }
            $oldPid = if ($before.Pid) { [int]$before.Pid } else { 0 }
            $stopped = Stop-Target "dash"
            if (-not $stopped) {
                exit 1
            }
            Start-Sleep -Milliseconds 600
            $ok = Start-Dash -PreviousBootId $oldBoot -PreviousPid $oldPid
            if (-not $ok) {
                exit 1
            }
        }
    }
    "logs" {
        if ($Target -eq "streamlit") {
            Show-StreamlitRetiredNotice
        } else {
            Show-Logs $Lines
        }
    }
    default {
        if ($Command -in @("-h", "--help", "help")) {
            Write-Host @"
Pikachu Quantitative Platform Dashboard CLI (Plotly Dash Standard)

Usage:
  pika                     Start Dash dashboard on port 8050 (default)
  pika status              Show status, PID, and boot_id of Dash UI
  pika dash                Start Dash dashboard on port 8050
  pika stop                Stop running Dash dashboard
  pika restart             Restart Dash dashboard and verify fresh boot_id
  pika logs                Display recent logs
  pika help                Show this help message

Note: Streamlit has been decommissioned in favor of Plotly Dash.
"@
        } else {
            Write-Host "Unknown command: '$Command'. Run 'pika help' for usage." -ForegroundColor Red
        }
    }
}
