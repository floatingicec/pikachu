<#
.SYNOPSIS
    Pika - Unified CLI for Pikachu Quantitative Platform Dashboard (Plotly Dash standard).
.DESCRIPTION
    Manages the official Plotly Dash dashboard service on port 8050 from C:\PythonN.
    Streamlit has been decommissioned in favor of the unified Plotly Dash platform.
.EXAMPLE
    pika                 # Starts Dash (default)
    pika status          # Checks health and port status of Dash UI
    pika dash            # Starts Dash dashboard (port 8050)
    pika stop            # Stops Dash
    pika restart         # Restarts Dash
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

# 1. Resolve Project Root (strictly local C:\PythonN or explicit $env:PIKA_ROOT; never prefer U:\PythonN)
if ($env:PIKA_ROOT -and (Test-Path (Join-Path $env:PIKA_ROOT "pikachu_dash.py"))) {
    $ProjectRoot = $env:PIKA_ROOT
} elseif (Test-Path "C:\PythonN\pikachu_dash.py") {
    $ProjectRoot = "C:\PythonN"
} else {
    $ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
    if ($ScriptDir -and (Test-Path (Join-Path $ScriptDir "pikachu_dash.py"))) {
        $ProjectRoot = $ScriptDir
    } else {
        $ProjectRoot = (Get-Location).Path
    }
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

# 4. Find Running Processes by Port, PID file, or Command Line
function Get-DashboardProcesses([string]$Name = "dash") {
    $pids = @()
    $pidFile = Join-Path $ProjectRoot ".pika.pid"
    if (Test-Path $pidFile) {
        $savedPids = Get-Content $pidFile -ErrorAction SilentlyContinue | Where-Object { $_ -match '^\d+$' }
        if ($savedPids) {
            $savedPid = [int]($savedPids | Select-Object -First 1)
            $p = Get-Process -Id $savedPid -ErrorAction SilentlyContinue
            if ($p -and $p.ProcessName -match "python|cmd") {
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
    $procs = Get-CimInstance Win32_Process -Filter "name = 'python.exe' or name = 'pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match "run_dash\.py|pikachu_dash\.py|dash_app[/\\]app\.py" }
    if ($procs) {
        $pids += ($procs | Select-Object -ExpandProperty ProcessId)
    }
    return ($pids | Select-Object -Unique | Where-Object { $_ -gt 0 })
}

# 5. Check Health Endpoint
function Test-HttpHealth([int]$Port = 8050, [int]$TimeoutSec = 2) {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$Port" -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
        return [PSCustomObject]@{
            Online = $true
            StatusCode = $resp.StatusCode
        }
    } catch {
        $tcp = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
        if ($tcp) {
            return [PSCustomObject]@{
                Online = $true
                StatusCode = 200
            }
        }
        return [PSCustomObject]@{
            Online = $false
            StatusCode = 0
        }
    }
}

# 6. Detached Background Process Launcher
function Start-DaemonProcess([string]$Executable, [string]$Arguments, [string]$WorkDir, [string]$OutLog, [string]$ErrLog) {
    $env:PYTHONPATH = $WorkDir
    # Launch via WMI so process is detached from caller console/job and survives script/session termination
    try {
        $cmd = "cmd.exe /d /c `"set `"PYTHONPATH=$WorkDir`" && `"$Executable`" $Arguments > `"$OutLog`" 2> `"$ErrLog`"`""
        $res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine = $cmd
            CurrentDirectory = $WorkDir
        } -ErrorAction Stop
        if ($res.ReturnValue -eq 0 -and $res.ProcessId -gt 0) {
            return $res.ProcessId
        }
    } catch {
        # Fallback to direct Start-Process if WMI is unavailable
    }

    $proc = Start-Process -FilePath $Executable `
                          -ArgumentList $Arguments `
                          -WorkingDirectory $WorkDir `
                          -RedirectStandardOutput $OutLog `
                          -RedirectStandardError $ErrLog `
                          -WindowStyle Hidden `
                          -PassThru
    return $proc.Id
}

# 7. Status Command
function Show-Status {
    Write-Host "`n=== Pikachu Quantitative Platform Status ===" -ForegroundColor Cyan
    Write-Host "Project Root : $ProjectRoot"
    $py = Get-PythonInterpreter
    Write-Host "Python Env   : $py`n"

    # Dash
    $dashPids = Get-DashboardProcesses "dash"
    $dashHealth = Test-HttpHealth 8050 2
    if ($dashHealth.Online) {
        $pidStr = if ($dashPids.Count -gt 0) { $dashPids -join ", " } else { "Active" }
        Write-Host " [ONLINE] Dash UI" -ForegroundColor Green
        Write-Host "          URL    : http://localhost:8050"
        Write-Host "          PID    : $pidStr"
        Write-Host "          HTTP   : $($dashHealth.StatusCode) OK"
    } elseif ($dashPids.Count -gt 0) {
        Write-Host " [WARMING UP] Dash UI" -ForegroundColor Yellow
        Write-Host "          PID    : $($dashPids -join ', ')"
        Write-Host "          Status : Initializing modules / opening port 8050..."
    } else {
        Write-Host " [STOPPED] Dash UI (port 8050 is inactive)" -ForegroundColor Gray
    }

    Write-Host ""
}

# 8. Start Dash
function Start-Dash {
    $existing = Get-DashboardProcesses "dash"
    $health = Test-HttpHealth 8050 1
    if ($health.Online) {
        Write-Host "[ALREADY RUNNING] Dash is already active on http://localhost:8050 (PID: $($existing -join ', '))." -ForegroundColor Yellow
        Write-Host "Use 'pika restart' to reload." -ForegroundColor Gray
        return
    }

    $python = Get-PythonInterpreter
    Load-EnvFile
    $env:PYTHONPATH = $ProjectRoot
    $outLog = Join-Path $ProjectRoot "dash_out.log"
    $errLog = Join-Path $ProjectRoot "dash_err.log"

    Write-Host "Starting Pikachu Dash dashboard on http://localhost:8050..." -ForegroundColor Cyan
    $runScript = Join-Path $ProjectRoot "pikachu_dash.py"
    $pidCreated = Start-DaemonProcess -Executable $python -Arguments "-u `"$runScript`"" -WorkDir $ProjectRoot -OutLog $outLog -ErrLog $errLog

    $pidFile = Join-Path $ProjectRoot ".pika.pid"
    Set-Content -Path $pidFile -Value $pidCreated -Encoding Ascii

    Write-Host "Daemon launched (PID: $pidCreated). Initializing WSGI server..." -ForegroundColor Gray

    # Poll for port ready up to 45 seconds
    $ready = $false
    for ($i = 0; $i -lt 45; $i++) {
        Start-Sleep -Seconds 1
        $h = Test-HttpHealth 8050 1
        if ($h.Online) {
            $ready = $true
            break
        }
        $dashProcs = Get-DashboardProcesses "dash"
        if ($i -gt 6 -and $dashProcs.Count -eq 0) {
            Write-Host "[ERROR] Dash process exited unexpectedly." -ForegroundColor Red
            if (Test-Path $errLog) {
                Write-Host "Recent errors from ${errLog}:" -ForegroundColor Red
                Get-Content $errLog -Tail 15 | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
            }
            return
        }
    }

    if ($ready) {
        Write-Host "[SUCCESS] Dash UI is live at: http://localhost:8050" -ForegroundColor Green
    } else {
        Write-Host "[STARTED] Dash process launched. Check 'pika status' or 'pika logs'." -ForegroundColor Yellow
    }
}

# 9. Stop Process
function Stop-Target([string]$Name = "dash") {
    $pids = Get-DashboardProcesses $Name
    if ($pids.Count -eq 0) {
        Write-Host "No active Dash process found." -ForegroundColor Gray
        $pidFile = Join-Path $ProjectRoot ".pika.pid"
        if (Test-Path $pidFile) { Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue }
        return
    }

    # Gather full process trees (including parent cmd.exe wrappers and children)
    $allPidsToKill = [System.Collections.Generic.HashSet[int]]::new()
    foreach ($p in $pids) {
        $null = $allPidsToKill.Add($p)
        $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $p" -ErrorAction SilentlyContinue
        foreach ($c in $children) { $null = $allPidsToKill.Add($c.ProcessId) }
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

    # Clean pid file
    $pidFile = Join-Path $ProjectRoot ".pika.pid"
    if (Test-Path $pidFile) { Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue }

    # Wait up to 5 seconds for processes and ports to fully release before returning
    for ($i = 0; $i -lt 10; $i++) {
        $remaining = Get-DashboardProcesses $Name
        if ($remaining.Count -eq 0) { break }
        Start-Sleep -Milliseconds 500
    }
}

# 10. Show Logs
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

# 11. Command Dispatcher
switch ($Command.ToLower()) {
    "status" {
        Show-Status
    }
    "dash" {
        Start-Dash
    }
    "streamlit" {
        Show-StreamlitRetiredNotice
    }
    "both" {
        Show-StreamlitRetiredNotice
        Start-Dash
    }
    "start" {
        if ($Target -eq "streamlit") { Show-StreamlitRetiredNotice }
        elseif ($Target -eq "both") { Show-StreamlitRetiredNotice; Start-Dash }
        else { Start-Dash }
    }
    "stop" {
        if ($Target -eq "streamlit") {
            Show-StreamlitRetiredNotice
        } else {
            Stop-Target "dash"
        }
    }
    "restart" {
        if ($Target -eq "streamlit") {
            Show-StreamlitRetiredNotice
        } else {
            Write-Host "Restarting Pikachu Dash dashboard..." -ForegroundColor Cyan
            Stop-Target "dash"
            Start-Sleep -Seconds 1
            Start-Dash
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
  pika status              Show status and health of Dash UI
  pika dash                Start Dash dashboard on port 8050
  pika stop                Stop running Dash dashboard
  pika restart             Restart Dash dashboard
  pika logs                Display recent logs
  pika help                Show this help message

Note: Streamlit has been decommissioned in favor of Plotly Dash.
"@
        } else {
            Write-Host "Unknown command: '$Command'. Run 'pika help' for usage." -ForegroundColor Red
        }
    }
}
