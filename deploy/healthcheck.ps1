# Проверка живости сайта и туннеля. Запускается планировщиком каждые 5 минут.
$ErrorActionPreference = "Continue"
$env:TUNA_API_KEY = "tak_129hpczsw84aa6n24nvaqsdzh7m1j5ca"

function Test-Site {
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -UseBasicParsing -TimeoutSec 10
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

if (-not (Test-Site)) {
    Write-Output "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') сайт не отвечает, перезапуск службы"
    Restart-Service MilkSupply -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 15
}

if (-not (Get-Process tuna -ErrorAction SilentlyContinue)) {
    Write-Output "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') запуск туннеля Tuna"
    Start-Process -FilePath "C:\moloko\.tools\tuna\tuna.exe" `
        -ArgumentList "http", "8000", "--subdomain=royal-turtle-6738", "--no-colors", "--inspect=false" `
        -WindowStyle Hidden
}
