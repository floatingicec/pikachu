<#
.SYNOPSIS
    Pika - Unified CLI for Pikachu Quantitative Platform Dashboards.
.DESCRIPTION
    Manages Plotly Dash (port 8050) and Streamlit (port 8503) services.
    Supports starting, stopping, restarting, status checks, and log inspection.
.EXAMPLE
    pika                 # Starts Dash (default)
    pika status          # Checks health and port status of all dashboards
    pika dash            # Starts Dash dashboard (port 8050)
    pika streamlit       # Starts Streamlit dashboard (port 8503)
    pika both            # Starts both dashboards
    pika stop [target]   # Stops dash, streamlit, or all
    pika restart [target]# Restarts dash, streamlit, or both
    pika logs [target]   # Displays recent stdout/stderr logs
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

# 1. Resolve Project Root
if (Test-Path "U:\PythonN\run_dash.py") {
    $ProjectRoot = "U:\PythonN"
} else {
    $ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
    if ($ScriptDir -and (Test-Path "$ScriptDir\run_dash.py")) {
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

# 4. Find Running Processes by Port or Command Line
function Get-DashboardProcesses([string]$Name) {
    $pids = @()
    if ($Name -eq "dash") {
        $tcp = Get-NetTCPConnection -LocalPort 8050 -State Listen -ErrorAction SilentlyContinue
        if ($tcp) {
            $pids += ($tcp | Select-Object -ExpandProperty OwningProcess)
        }
        $procs = Get-CimInstance Win32_Process -Filter "name = 'python.exe' or name = 'pythonw.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -match "run_dash\.py|pikachu_dash\.py|dash_app[/\\]app\.py" }
        if ($procs) {
            $pids += ($procs | Select-Object -ExpandProperty ProcessId)
        }
    } elseif ($Name -eq "streamlit") {
        $tcp = Get-NetTCPConnection -LocalPort 8503 -State Listen -ErrorAction SilentlyContinue
        if ($tcp) {
            $pids += ($tcp | Select-Object -ExpandProperty OwningProcess)
        }
        $procs = Get-CimInstance Win32_Process -Filter "name = 'python.exe' or name = 'pythonw.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -match "streamlit\s+run" }
        if ($procs) {
            $pids += ($procs | Select-Object -ExpandProperty ProcessId)
        }
    }
    return ($pids | Select-Object -Unique | Where-Object { $_ -gt 0 })
}

# 5. Check Health Endpoint
function Test-HttpHealth([int]$Port, [int]$TimeoutSec = 2) {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$Port" -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
        return [PSCustomObject]@{
            Online = $true
            StatusCode = $resp.StatusCode
        }
    } catch {
        return [PSCustomObject]@{
            Online = $false
            StatusCode = 0
        }
    }
}

# 6. Detached Background Process Launcher
function Start-DaemonProcess([string]$Executable, [string]$Arguments, [string]$WorkDir, [string]$OutLog, [string]$ErrLog) {
    $runnerScript = Join-Path $WorkDir ".pika_run.bat"
    $scriptContent = "@echo off`r`npushd `"$WorkDir`"`r`n`"$Executable`" $Arguments > `"$OutLog`" 2> `"$ErrLog`"`r`npopd"
    [System.IO.File]::WriteAllText($runnerScript, $scriptContent, [System.Text.Encoding]::ASCII)
    $res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = "cmd.exe /c `"$runnerScript`""
        CurrentDirectory = $WorkDir
    }
    if ($res.ReturnValue -eq 0) {
        return $res.ProcessId
    } else {
        throw "Failed to create daemon process. ReturnValue: $($res.ReturnValue)"
    }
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

    # Streamlit
    $stPids = Get-DashboardProcesses "streamlit"
    $stHealth = Test-HttpHealth 8503 2
    if ($stHealth.Online) {
        $pidStr = if ($stPids.Count -gt 0) { $stPids -join ", " } else { "Active" }
        Write-Host " [ONLINE] Streamlit UI" -ForegroundColor Green
        Write-Host "          URL    : http://localhost:8503"
        Write-Host "          PID    : $pidStr"
        Write-Host "          HTTP   : $($stHealth.StatusCode) OK"
    } elseif ($stPids.Count -gt 0) {
        Write-Host " [WARMING UP] Streamlit UI" -ForegroundColor Yellow
        Write-Host "          PID    : $($stPids -join ', ')"
        Write-Host "          Status : Initializing..."
    } else {
        Write-Host " [STOPPED] Streamlit UI (port 8503 is inactive)" -ForegroundColor Gray
    }
    Write-Host ""
}

# 8. Start Dash
function Start-Dash {
    $existing = Get-DashboardProcesses "dash"
    $health = Test-HttpHealth 8050 1
    if ($health.Online) {
        Write-Host "[ALREADY RUNNING] Dash is already active on http://localhost:8050 (PID: $($existing -join ', '))." -ForegroundColor Yellow
        Write-Host "Use 'pika restart dash' to reload." -ForegroundColor Gray
        return
    }

    $python = Get-PythonInterpreter
    Load-EnvFile
    $outLog = Join-Path $ProjectRoot "dash_out.log"
    $errLog = Join-Path $ProjectRoot "dash_err.log"

    Write-Host "Starting Pikachu Dash dashboard on http://localhost:8050..." -ForegroundColor Cyan
    $runScript = Join-Path $ProjectRoot "run_dash.py"
    $pidCreated = Start-DaemonProcess -Executable $python -Arguments "-u `"$runScript`"" -WorkDir $ProjectRoot -OutLog $outLog -ErrLog $errLog

    Write-Host "Daemon launched (PID: $pidCreated). Initializing WSGI server..." -ForegroundColor Gray

    # Poll for port ready up to 25 seconds
    $ready = $false
    for ($i = 0; $i -lt 25; $i++) {
        Start-Sleep -Seconds 1
        $h = Test-HttpHealth 8050 1
        if ($h.Online) {
            $ready = $true
            break
        }
    }

    if ($ready) {
        Write-Host "[SUCCESS] Dash UI is live at: http://localhost:8050" -ForegroundColor Green
    } else {
        Write-Host "[STARTED] Dash process launched. Check 'pika status' or 'pika logs dash'." -ForegroundColor Yellow
    }
}

# 9. Start Streamlit
function Start-Streamlit {
    $existing = Get-DashboardProcesses "streamlit"
    $health = Test-HttpHealth 8503 1
    if ($health.Online) {
        Write-Host "[ALREADY RUNNING] Streamlit is already active on http://localhost:8503 (PID: $($existing -join ', '))." -ForegroundColor Yellow
        Write-Host "Use 'pika restart streamlit' to reload." -ForegroundColor Gray
        return
    }

    $python = Get-PythonInterpreter
    Load-EnvFile
    $outLog = Join-Path $ProjectRoot "st_out.log"
    $errLog = Join-Path $ProjectRoot "st_err.log"

    Write-Host "Starting Streamlit dashboard on http://localhost:8503..." -ForegroundColor Cyan
    $stScript = Join-Path $ProjectRoot "src\dashboard\pikachu.py"
    $pidCreated = Start-DaemonProcess -Executable $python -Arguments "-u -m streamlit run `"$stScript`" --server.port 8503 --server.headless true" -WorkDir $ProjectRoot -OutLog $outLog -ErrLog $errLog

    Write-Host "Daemon launched (PID: $pidCreated). Initializing..." -ForegroundColor Gray

    $ready = $false
    for ($i = 0; $i -lt 15; $i++) {
        Start-Sleep -Seconds 1
        $h = Test-HttpHealth 8503 1
        if ($h.Online) {
            $ready = $true
            break
        }
    }

    if ($ready) {
        Write-Host "[SUCCESS] Streamlit UI is live at: http://localhost:8503" -ForegroundColor Green
    } else {
        Write-Host "[STARTED] Streamlit process running. Check logs with 'pika logs streamlit'." -ForegroundColor Yellow
    }
}

# 10. Stop Process
function Stop-Target([string]$Name) {
    $pids = Get-DashboardProcesses $Name
    if ($pids.Count -eq 0) {
        Write-Host "No active $Name process found." -ForegroundColor Gray
        return
    }
    foreach ($procId in $pids) {
        try {
            Stop-Process -Id $procId -Force -ErrorAction Stop
            Write-Host "Stopped $Name process (PID: $procId)." -ForegroundColor Green
        } catch {
            Write-Host "Could not stop PID $procId : $_" -ForegroundColor Red
        }
    }
    # Wait up to 5 seconds for processes and ports to fully release
    for ($i = 0; $i -lt 10; $i++) {
        $remaining = Get-DashboardProcesses $Name
        if ($remaining.Count -eq 0) { break }
        Start-Sleep -Milliseconds 500
    }
}

# 11. Show Logs
function Show-Logs([string]$Name, [int]$TailCount) {
    if ($Name -eq "dash") {
        $out = Join-Path $ProjectRoot "dash_out.log"
        $err = Join-Path $ProjectRoot "dash_err.log"
        Write-Host "=== Dash Standard Output ($out) ===" -ForegroundColor Cyan
        if (Test-Path $out) { Get-Content $out -Tail $TailCount } else { Write-Host "(File does not exist)" -ForegroundColor Gray }
        Write-Host "`n=== Dash Standard Error ($err) ===" -ForegroundColor Yellow
        if (Test-Path $err) { Get-Content $err -Tail $TailCount } else { Write-Host "(File does not exist)" -ForegroundColor Gray }
    } elseif ($Name -eq "streamlit") {
        $out = Join-Path $ProjectRoot "st_out.log"
        $err = Join-Path $ProjectRoot "st_err.log"
        Write-Host "=== Streamlit Standard Output ($out) ===" -ForegroundColor Cyan
        if (Test-Path $out) { Get-Content $out -Tail $TailCount } else { Write-Host "(File does not exist)" -ForegroundColor Gray }
        Write-Host "`n=== Streamlit Standard Error ($err) ===" -ForegroundColor Yellow
        if (Test-Path $err) { Get-Content $err -Tail $TailCount } else { Write-Host "(File does not exist)" -ForegroundColor Gray }
    }
}

# 12. Command Dispatcher
switch ($Command.ToLower()) {
    "status" {
        Show-Status
    }
    "dash" {
        Start-Dash
    }
    "streamlit" {
        Start-Streamlit
    }
    "start" {
        if ($Target -eq "streamlit") { Start-Streamlit }
        elseif ($Target -eq "both") { Start-Dash; Start-Streamlit }
        else { Start-Dash }
    }
    "both" {
        Start-Dash
        Start-Streamlit
    }
    "stop" {
        if ($Target -eq "all" -or $Target -eq "both") {
            Stop-Target "dash"
            Stop-Target "streamlit"
        } elseif ($Target -eq "streamlit") {
            Stop-Target "streamlit"
        } else {
            Stop-Target "dash"
        }
    }
    "restart" {
        if ($Target -eq "all" -or $Target -eq "both") {
            Stop-Target "dash"
            Stop-Target "streamlit"
            Start-Sleep -Seconds 1
            Start-Dash
            Start-Streamlit
        } elseif ($Target -eq "streamlit") {
            Stop-Target "streamlit"
            Start-Sleep -Seconds 1
            Start-Streamlit
        } else {
            Stop-Target "dash"
            Start-Sleep -Seconds 1
            Start-Dash
        }
    }
    "logs" {
        Show-Logs $Target $Lines
    }
    default {
        if ($Command -in @("-h", "--help", "help")) {
            Write-Host @"
Pikachu Quantitative Platform Dashboard CLI

Usage:
  pika                     Start Dash dashboard (default)
  pika status              Show status and health of all dashboards
  pika dash                Start Dash dashboard on port 8050
  pika streamlit           Start Streamlit dashboard on port 8503
  pika both                Start both Dash and Streamlit dashboards
  pika stop [target]       Stop running dashboard ('dash', 'streamlit', or 'all')
  pika restart [target]    Restart dashboard ('dash', 'streamlit', or 'both')
  pika logs [target]       Display recent logs ('dash' or 'streamlit')
  pika help                Show this help message
"@
        } else {
            Write-Host "Unknown command: '$Command'. Run 'pika help' for usage." -ForegroundColor Red
        }
    }
}
