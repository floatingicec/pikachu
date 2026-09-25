$env:DEEPSEEK_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
$env:OPENAI_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
$env:MINIMAX_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
$env:GROQ_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
$env:GEMINI_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"


$logDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Write-Host "Starting Dash dashboard on http://localhost:8050..."
Start-Process -FilePath "C:\Users\carso\anaconda3\envs\antig\python.exe" -ArgumentList "-u run_dash.py" -RedirectStandardOutput "$logDir\dash_out.log" -RedirectStandardError "$logDir\dash_err.log" -NoNewWindow -WorkingDirectory $logDir
Write-Host "Dash UI launched in background at: http://localhost:8050"
