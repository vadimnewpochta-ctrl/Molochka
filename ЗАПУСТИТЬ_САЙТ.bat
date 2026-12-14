@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title Учёт поставок сырья — запуск

echo ============================================
echo   Учёт поставок сырья — запуск сайта
echo ============================================
echo.

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY (
  where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  for %%P in (
    "%ProgramFiles%\Python312\python.exe"
    "%ProgramFiles%\Python313\python.exe"
    "%ProgramFiles%\Python314\python.exe"
    "%ProgramFiles%\Python311\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
  ) do if not defined PY if exist "%%~P" set "PY=%%~P"
)
if not defined PY (
  echo [ОШИБКА] Python не найден.
  echo Установите Python 3.11+ с https://www.python.org/downloads/windows/
  echo При установке отметьте "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Создаю виртуальное окружение .venv ...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [ОШИБКА] Не удалось создать виртуальное окружение.
    pause
    exit /b 1
  )
)
set "VPY=%~dp0.venv\Scripts\python.exe"

"%VPY%" -c "import fastapi" >nul 2>nul
if errorlevel 1 (
  echo Устанавливаю зависимости, первый запуск может занять 2-5 минут ...
  "%VPY%" -m pip install --upgrade pip >nul 2>nul
  "%VPY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [ОШИБКА] Не удалось установить зависимости. Проверьте интернет.
    pause
    exit /b 1
  )
)

if not exist ".env" (
  echo Создаю файл настроек .env ...
  "%VPY%" scripts\prepare_env.py
  if errorlevel 1 (
    pause
    exit /b 1
  )
)

echo.
"%VPY%" scripts\check_ready.py
if errorlevel 1 (
  echo.
  echo Запуск остановлен: база данных не готова.
  echo Смотрите подсказку выше или запустите ПОДГОТОВИТЬ_БАЗУ.bat
  pause
  exit /b 1
)

if /I "%~1"=="--check" (
  echo.
  echo Проверка пройдена. Запуск сайта пропущен ^(--check^).
  exit /b 0
)

echo.
echo Применяю миграции базы данных ...
"%VPY%" -m alembic upgrade head
if errorlevel 1 (
  echo [ОШИБКА] Миграции не применились. Проверьте подключение к базе.
  pause
  exit /b 1
)

echo.
echo Добавляю демонстрационные данные, если база пустая ...
"%VPY%" scripts\seed_demo.py
"%VPY%" scripts\seed_extra.py

echo.
echo Сайт запускается: http://127.0.0.1:8000/ui
echo Остановить — закройте это окно или нажмите Ctrl+C.
start "" cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8000/ui"
"%VPY%" -m uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
