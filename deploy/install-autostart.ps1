# =============================================================================
#  Автозапуск приложения при старте Windows через Планировщик задач.
#  Альтернатива службе, если регистрация службы недоступна.
#  Запуск от имени администратора:
#      powershell -ExecutionPolicy Bypass -File deploy\install-autostart.ps1
#
#  Удаление:
#      powershell -ExecutionPolicy Bypass -File deploy\uninstall-autostart.ps1
# =============================================================================

param(
    [string]$Root      = "C:\moloko",
    [string]$TaskName  = "MilkSupply",
    [int]   $Port      = 8000,
    [switch]$AtLogon
)

$ErrorActionPreference = "Stop"
$runner = Join-Path $Root "deploy\service_runner.ps1"
if (-not (Test-Path $runner)) { throw "Не найден скрипт запуска: $runner" }

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runner`""

if ($AtLogon) {
    # Запуск при входе пользователя (не требует пароля службы)
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
        -LogonType Interactive -RunLevel Highest
    Write-Host "Триггер: вход пользователя $env:USERNAME"
} else {
    # Запуск при старте системы от имени SYSTEM
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" `
        -LogonType ServiceAccount -RunLevel Highest
    Write-Host "Триггер: старт системы (SYSTEM)"
}

$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Days 0) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings `
    -Description "Веб-приложение «Учёт поставок сырья» (порт $Port)" -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName
Start-Sleep -Seconds 12

$ok = $false
for ($i = 0; $i -lt 6; $i++) {
    try {
        $health = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -UseBasicParsing -TimeoutSec 10
        Write-Host "Проверка /health: $($health.StatusCode) $($health.Content)"
        $ok = $true
        break
    } catch { Start-Sleep -Seconds 5 }
}

if ($ok) { Write-Host "Интерфейс: http://127.0.0.1:$Port/ui" }
else { Write-Warning "Приложение не ответило. Смотрите журнал: $Root\logs\service.log" }
