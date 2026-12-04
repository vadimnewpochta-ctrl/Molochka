# =============================================================================
#  Самоподписанный сертификат для HTTPS (тестовая эксплуатация).
#  Запуск от имени администратора:
#      powershell -ExecutionPolicy Bypass -File deploy\make-cert.ps1
#
#  Обёртка над deploy\gen_cert.py (библиотека cryptography, без openssl).
#  Результат: deploy\certs\milk.crt и deploy\certs\milk.key (PEM).
#
#  Для эксплуатации используйте сертификат удостоверяющего центра и nginx
#  (см. deploy\nginx.conf).
# =============================================================================

param(
    [string]$Root = "C:\moloko"
)

$ErrorActionPreference = "Stop"
$python = Join-Path $Root ".venv\Scripts\python.exe"
$script = Join-Path $Root "deploy\gen_cert.py"

if (-not (Test-Path $python)) { throw "Не найдено виртуальное окружение: $python" }
if (-not (Test-Path $script)) { throw "Не найден генератор сертификата: $script" }

& $python $script
if ($LASTEXITCODE -ne 0) { throw "Не удалось создать сертификат" }

Write-Host ""
Write-Host "Запуск HTTPS: powershell -ExecutionPolicy Bypass -File deploy\run_https.ps1"
Write-Host "Интерфейс:    https://localhost:8443/ui"
