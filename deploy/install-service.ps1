# =============================================================================
#  Установка веб-приложения «Учёт поставок сырья» как службы Windows.
#  Запуск от имени администратора:
#      powershell -ExecutionPolicy Bypass -File deploy\install-service.ps1
#
#  Используется pywin32: процесс службы сам поднимает uvicorn, поэтому Windows
#  видит полноценную службу, а не консольный процесс.
# =============================================================================

param(
    [string]$Root        = "C:\moloko",
    [string]$ServiceName = "MilkSupply",
    [int]   $Port        = 8000
)

$ErrorActionPreference = "Stop"

$python = Join-Path $Root ".venv\Scripts\python.exe"
$script = Join-Path $Root "deploy\win_service.py"

if (-not (Test-Path $python)) { throw "Не найдено виртуальное окружение: $python" }
if (-not (Test-Path $script)) { throw "Не найден модуль службы: $script" }

# Проверяем наличие pywin32
& $python -c "import win32serviceutil" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Устанавливаю pywin32…"
    & $python -m pip install pywin32 | Out-Null
}

$existing = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "Служба $ServiceName уже существует — останавливаю и удаляю."
    Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
    & $python $script remove | Out-Null
    Start-Sleep -Seconds 1
}

$env:MILK_PORT = $Port
$env:PYTHONIOENCODING = "utf-8"

Write-Host "Регистрирую службу $ServiceName (порт $Port)…"
& $python $script --startup auto install
if ($LASTEXITCODE -ne 0) { throw "Не удалось установить службу (код $LASTEXITCODE)" }

# Автоматический перезапуск при сбое
& sc.exe failure $ServiceName reset= 86400 actions= restart/5000/restart/10000/restart/30000 | Out-Null

Start-Service -Name $ServiceName
Start-Sleep -Seconds 10

$svc = Get-Service -Name $ServiceName
Write-Host "Служба: $($svc.Status)"

$ok = $false
for ($i = 0; $i -lt 6; $i++) {
    try {
        $health = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -UseBasicParsing -TimeoutSec 10
        Write-Host "Проверка /health: $($health.StatusCode) $($health.Content)"
        $ok = $true
        break
    } catch {
        Start-Sleep -Seconds 5
    }
}

if ($ok) {
    Write-Host "Интерфейс: http://127.0.0.1:$Port/ui"
} else {
    Write-Warning "Приложение не ответило. Журнал: Get-EventLog -LogName Application -Source $ServiceName -Newest 20"
}

Write-Host "Управление: Start-Service $ServiceName | Stop-Service $ServiceName | Restart-Service $ServiceName"
