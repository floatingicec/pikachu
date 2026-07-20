$env:DEEPSEEK_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
$env:OPENAI_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
$env:MINIMAX_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
$env:GROQ_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
$env:GEMINI_API_KEY = "sk-9c32dfc4b36f4047b8a8d6c5927c1d2a"
$env:DB_PASSWORD = ""
$env:DB_USER = ""

$logDir = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Starting Streamlit dashboard on port 8503..."
Start-Process -FilePath "C:\Users\carso\anaconda3\envs\antig\python.exe" -ArgumentList "-u -m streamlit run src/dashboard/pikachu.py --server.port 8503" -RedirectStandardOutput "$logDir\st_out.log" -RedirectStandardError "$logDir\st_err.log" -NoNewWindow -WorkingDirectory $logDir

Write-Host "Starting Dash dashboard on port 8050..."
Start-Process -FilePath "C:\Users\carso\anaconda3\envs\antig\python.exe" -ArgumentList "-u pikachu_dash.py" -RedirectStandardOutput "$logDir\dash_out.log" -RedirectStandardError "$logDir\dash_err.log" -NoNewWindow -WorkingDirectory $logDir

Write-Host "Both dashboards have been launched in the background!"
Write-Host "- Streamlit UI is available at: http://localhost:8503"
Write-Host "- Dash UI is available at: http://localhost:8050"
