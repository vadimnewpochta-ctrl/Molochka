@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Резервная копия базы

echo ============================================
echo   Резервная копия базы данных
echo ============================================
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [ОШИБКА] Сначала запустите ЗАПУСТИТЬ_САЙТ.bat — он создаст окружение.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" scripts\backup_now.py
if errorlevel 1 (
  echo.
  echo Не удалось создать копию. Проверьте, что PostgreSQL запущен.
  pause
  exit /b 1
)

echo.
echo Копия лежит в папке backups рядом с сайтом.
echo Для восстановления: pg_restore -U milk_app -h localhost -d milk_supply --clean --if-exists backups\имя_файла.dump
pause
