# =============================================================================
#  Запуск приложения по HTTPS (без reverse-proxy).
#  Требуется сертификат: powershell -ExecutionPolicy Bypass -File deploy\make-cert.ps1
# =============================================================================

param(
    [string]$Root = "C:\moloko",
    [int]   $Port = 8443,
    [string]$CertDir = "C:\moloko\deploy\certs"
)

$ErrorActionPreference = "Stop"
$uvicorn = Join-Path $Root ".venv\Scripts\uvicorn.exe"
$cert = Join-Path $CertDir "milk.crt"
$key  = Join-Path $CertDir "milk.key"

if (-not (Test-Path $cert)) { throw "Нет сертификата: $cert. Сначала выполните deploy\make-cert.ps1" }
if (-not (Test-Path $key))  { throw "Нет ключа: $key. Экспортируйте из PFX (см. вывод make-cert.ps1)" }

Set-Location $Root
Write-Host "Запуск HTTPS на порту $Port…"
& $uvicorn app.main:app --host 0.0.0.0 --port $Port --ssl-keyfile $key --ssl-certfile $cert
