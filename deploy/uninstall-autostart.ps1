#  Удаление автозапуска через Планировщик задач.
#  Запуск от имени администратора:
#      powershell -ExecutionPolicy Bypass -File deploy\uninstall-autostart.ps1

param([string]$TaskName = "MilkSupply")

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $task) { Write-Host "Задача $TaskName не найдена."; exit 0 }

Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "Автозапуск $TaskName удалён."
