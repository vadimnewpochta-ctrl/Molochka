# =============================================================================
#  Резервное копирование базы данных PostgreSQL — «Учёт поставок сырья»
#  Windows PowerShell 5.1 / 7+
#
#  Запуск вручную:
#      powershell -ExecutionPolicy Bypass -File backup.ps1
#
#  По расписанию (Планировщик задач Windows) — ежедневно в 02:00:
#      schtasks /Create /SC DAILY /ST 02:00 /TN "MilkBackup" ^
#          /TR "powershell -ExecutionPolicy Bypass -File C:\moloko\backup.ps1"
#
#  Восстановление:
#      pg_restore -h localhost -p 5432 -U milk_app -d milk_supply --clean --if-exists файл.dump
# =============================================================================

param(
    [string]$PgBin     = "C:\Program Files\PostgreSQL\19\bin",
    [string]$DbHost    = "localhost",
    [int]   $Port      = 5432,
    [string]$Database  = "milk_supply",
    [string]$DbUser    = "milk_app",
    [string]$BackupDir = "C:\moloko\backups",
    [int]   $KeepDays  = 30
)

$ErrorActionPreference = "Stop"
$env:PGPASSWORD = $env:MILK_DB_PASSWORD
if ([string]::IsNullOrWhiteSpace($env:PGPASSWORD)) { $env:PGPASSWORD = "strong_password" }

if (-not (Test-Path $BackupDir)) {
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
}

$stamp  = Get-Date -Format "yyyy-MM-dd_HH-mm"
$file   = Join-Path $BackupDir "$Database`_$stamp.dump"
$pgDump = Join-Path $PgBin "pg_dump.exe"

Write-Host "Резервное копирование базы '$Database' → $file"

# Формат custom: сжатие, восстановление через pg_restore с выбором объектов
& $pgDump -h $DbHost -p $Port -U $DbUser -d $Database -F c -f $file

if ($LASTEXITCODE -ne 0 -or -not (Test-Path $file)) {
    Write-Error "Ошибка pg_dump (код $LASTEXITCODE). Проверьте доступность сервера и пароль."
    exit 1
}

$size = [math]::Round((Get-Item $file).Length / 1MB, 2)
Write-Host "Готово: $file ($size МБ)"

# Контрольная сумма для проверки целостности
$hash = (Get-FileHash -Algorithm SHA256 -Path $file).Hash
"$hash  $(Split-Path $file -Leaf)" | Out-File "$file.sha256" -Encoding ascii

# Удаление копий старше KeepDays дней
$old = Get-ChildItem $BackupDir -Filter "$Database`_*.dump" |
       Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$KeepDays) }
foreach ($item in $old) {
    Write-Host "Удаление устаревшей копии: $($item.Name)"
    Remove-Item $item.FullName -Force
    Remove-Item "$($item.FullName).sha256" -Force -ErrorAction SilentlyContinue
}

Write-Host "Резервное копирование завершено. Хранятся копии за последние $KeepDays дней."
