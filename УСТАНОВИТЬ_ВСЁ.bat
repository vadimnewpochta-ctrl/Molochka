@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title Установка всего для сайта «Учёт поставок сырья»

if /I "%~1"=="--check" goto check_only

echo ==================================================
echo   Установка Python, Node.js и PostgreSQL
echo   (для чистого компьютера)
echo ==================================================
echo.

net session >nul 2>&1
if errorlevel 1 (
  echo Запрашиваю права администратора...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

set "PYEXE="
where python >nul 2>nul && set "PYEXE=python"
if not defined PYEXE if exist "C:\Program Files\Python312\python.exe" set "PYEXE=C:\Program Files\Python312\python.exe"
if not defined PYEXE if exist "C:\Program Files\Python313\python.exe" set "PYEXE=C:\Program Files\Python313\python.exe"
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"

if defined PYEXE (
  echo [OK] Python уже установлен.
) else (
  echo [1/3] Скачиваю Python 3.12.8 ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' -OutFile '%~dp0python_setup.exe'"
  if not exist "%~dp0python_setup.exe" goto fail
  echo Устанавливаю Python (тихий режим) ...
  "%~dp0python_setup.exe" /quiet InstallAllUsers=1 PrependPath=1 Include_pip=1 Include_test=0
  del "%~dp0python_setup.exe" >nul 2>nul
  set "PYEXE=C:\Program Files\Python312\python.exe"
  if not exist "%PYEXE%" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
  if not exist "%PYEXE%" (
    echo [ОШИБКА] Python не установился. Установите вручную с python.org,
    echo отметив "Add python.exe to PATH".
    pause
    exit /b 1
  )
  echo [OK] Python установлен.
)

set "NODEEXE="
where node >nul 2>nul && set "NODEEXE=node"
if not defined NODEEXE if exist "C:\Program Files\nodejs\node.exe" set "NODEEXE=C:\Program Files\nodejs\node.exe"

if defined NODEEXE (
  echo [OK] Node.js уже установлен.
) else (
  echo [2/3] Скачиваю Node.js 20 LTS ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://nodejs.org/dist/v20.18.1/node-v20.18.1-x64.msi' -OutFile '%~dp0node_setup.msi'"
  if not exist "%~dp0node_setup.msi" goto fail
  echo Устанавливаю Node.js (тихий режим) ...
  msiexec /i "%~dp0node_setup.msi" /qn /norestart
  del "%~dp0node_setup.msi" >nul 2>nul
  echo [OK] Node.js установлен.
)

set "PGREADY="
where psql >nul 2>nul && set "PGREADY=1"
if not defined PGREADY if exist "C:\Program Files\PostgreSQL\16\bin\psql.exe" set "PGREADY=1"
if not defined PGREADY if exist "C:\Program Files\PostgreSQL\17\bin\psql.exe" set "PGREADY=1"
if not defined PGREADY if exist "C:\Program Files\PostgreSQL\18\bin\psql.exe" set "PGREADY=1"
if not defined PGREADY if exist "C:\Program Files\PostgreSQL\19\bin\psql.exe" set "PGREADY=1"

if defined PGREADY (
  echo [OK] PostgreSQL уже установлен.
) else (
  echo [3/3] Скачиваю PostgreSQL 16 (около 357 МБ, подождите) ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://get.enterprisedb.com/postgresql/postgresql-16.4-1-windows-x64.exe' -OutFile '%~dp0postgres_setup.exe'"
  if not exist "%~dp0postgres_setup.exe" goto fail
  echo Устанавливаю PostgreSQL (тихий режим) ...
  "%~dp0postgres_setup.exe" --mode unattended --unattendedmodeui none --superpassword postgres --servicename postgresql-x64-16 --serverport 5432 --serviceaccount "NT AUTHORITY\NetworkService"
  del "%~dp0postgres_setup.exe" >nul 2>nul
  echo [OK] PostgreSQL установлен.
  timeout /t 5 /nobreak >nul
)

set "PSQL="
where psql >nul 2>nul && set "PSQL=psql"
if not defined PSQL if exist "C:\Program Files\PostgreSQL\16\bin\psql.exe" set "PSQL=C:\Program Files\PostgreSQL\16\bin\psql.exe"
if not defined PSQL if exist "C:\Program Files\PostgreSQL\17\bin\psql.exe" set "PSQL=C:\Program Files\PostgreSQL\17\bin\psql.exe"
if not defined PSQL if exist "C:\Program Files\PostgreSQL\18\bin\psql.exe" set "PSQL=C:\Program Files\PostgreSQL\18\bin\psql.exe"
if not defined PSQL if exist "C:\Program Files\PostgreSQL\19\bin\psql.exe" set "PSQL=C:\Program Files\PostgreSQL\19\bin\psql.exe"

if not defined PSQL (
  echo [ОШИБКА] Не найден psql. Установите PostgreSQL вручную.
  pause
  exit /b 1
)

echo.
echo Подготавливаю базу данных (пароль postgres)...
set "PGPASSWORD=postgres"
"%PSQL%" -U postgres -h localhost -p 5432 -f init_db.sql
if errorlevel 1 (
  echo [ВНИМАНИЕ] Не удалось автоматически подготовить базу.
  echo Запустите ПОДГОТОВИТЬ_БАЗУ.bat и введите пароль пользователя postgres.
  set "PGPASSWORD="
  pause
  exit /b 1
)
set "PGPASSWORD="

echo.
echo ==================================================
echo   Готово. Запускаю установку сайта...
echo ==================================================
call "%~dp0ЗАПУСТИТЬ_САЙТ.bat"
goto :eof

:check_only
echo Проверка компонентов:
set "PYOK="
where python >nul 2>nul && set "PYOK=1"
if not defined PYOK if exist "C:\Program Files\Python312\python.exe" set "PYOK=1"
if defined PYOK (echo   Python: есть) else (echo   Python: НЕТ — будет установлен)
set "NODEOK="
where node >nul 2>nul && set "NODEOK=1"
if not defined NODEOK if exist "C:\Program Files\nodejs\node.exe" set "NODEOK=1"
if defined NODEOK (echo   Node.js: есть) else (echo   Node.js: НЕТ — будет установлен)
set "PGOK="
where psql >nul 2>nul && set "PGOK=1"
if not defined PGOK if exist "C:\Program Files\PostgreSQL\16\bin\psql.exe" set "PGOK=1"
if not defined PGOK if exist "C:\Program Files\PostgreSQL\19\bin\psql.exe" set "PGOK=1"
if defined PGOK (echo   PostgreSQL: есть) else (echo   PostgreSQL: НЕТ — будет установлен)
exit /b 0

:fail
echo.
echo [ОШИБКА] Не удалось скачать установщик. Проверьте интернет и повторите.
pause
exit /b 1
