# =============================================================================
#  Удаление службы Windows «Учёт поставок сырья».
#  Запуск от имени администратора:
#      powershell -ExecutionPolicy Bypass -File deploy\uninstall-service.ps1
# =============================================================================

param([string]$ServiceName = "MilkSupply")

$ErrorActionPreference = "Continue"
$svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if (-not $svc) {
    Write-Host "Служба $ServiceName не найдена."
    exit 0
}

Write-Host "Остановка службы $ServiceName…"
Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
& sc.exe delete $ServiceName | Out-Null
Write-Host "Служба удалена."
