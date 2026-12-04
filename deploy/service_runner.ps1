# Запуск приложения в фоне (служба / планировщик / ручной запуск).
# Важно: uvicorn пишет в stderr, поэтому ErrorActionPreference не должен быть Stop —
# иначе PowerShell считает это ошибкой и завершает процесс.

$Root = Split-Path -Parent $PSScriptRoot
$Port = 8000
if ($env:MILK_PORT) { $Port = [int]$env:MILK_PORT }

# Кодировка: uvicorn пишет UTF-8, PowerShell по умолчанию читает OEM — иначе лог «кракозябрами»
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

Set-Location $Root

$logDir = Join-Path $Root "logs"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }
$log = Join-Path $logDir "service.log"
$python = Join-Path $Root ".venv\Scripts\python.exe"

"=== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') запуск, порт $Port ===" | Out-File -Append -Encoding utf8 $log

& $python -m uvicorn app.main:app --host 0.0.0.0 --port $Port 2>&1 |
    ForEach-Object { "$(Get-Date -Format 'HH:mm:ss') $_" | Out-File -Append -Encoding utf8 $log }
