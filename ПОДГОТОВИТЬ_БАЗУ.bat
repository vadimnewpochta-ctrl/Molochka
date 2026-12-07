@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Подготовка базы данных

echo ============================================
echo   Подготовка базы данных PostgreSQL
echo ============================================
echo.

set "PSQL="
where psql >nul 2>nul && set "PSQL=psql"
if not defined PSQL (
  for %%D in (
    "C:\Program Files\PostgreSQL\19\bin"
    "C:\Program Files\PostgreSQL\18\bin"
    "C:\Program Files\PostgreSQL\17\bin"
    "C:\Program Files\PostgreSQL\16\bin"
    "C:\Program Files\PostgreSQL\15\bin"
  ) do (
    if exist "%%~D\psql.exe" set "PSQL=%%~D\psql.exe"
  )
)
if not defined PSQL (
  echo [ОШИБКА] PostgreSQL не найден.
  echo Установите PostgreSQL 15+ с https://www.postgresql.org/download/windows/
  echo Затем запустите этот файл снова.
  pause
  exit /b 1
)

echo Найден: %PSQL%
echo.
echo Сейчас потребуется пароль пользователя postgres (заданный при установке).
echo.
"%PSQL%" -U postgres -h localhost -p 5432 -f init_db.sql
if errorlevel 1 (
  echo.
  echo [ОШИБКА] Не удалось подготовить базу. Проверьте пароль postgres.
  pause
  exit /b 1
)

echo.
echo Готово: роль milk_app и базы milk_supply / milk_supply_test созданы.
echo Теперь запустите ЗАПУСТИТЬ_САЙТ.bat
pause
