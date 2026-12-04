-- ============================================================================
--  init_db.sql — инициализация базы данных приложения
--  «Учёт поставок сырья» (Сморгонские молочные продукты)
--
--  Запуск от имени суперпользователя PostgreSQL:
--      psql -U postgres -h localhost -p 5432 -f init_db.sql
--  (в Windows: "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -f init_db.sql)
--
--  Скрипт идемпотентен: его можно запускать повторно (IF NOT EXISTS / ON_ERROR_STOP
--  не требуется). Пароль milk_app — пример; замените на свой и синхронизируйте с .env.
-- ============================================================================

-- 1. Роль (пользователь) приложения -------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'milk_app') THEN
        CREATE ROLE milk_app LOGIN PASSWORD 'strong_password';
    ELSE
        ALTER ROLE milk_app LOGIN PASSWORD 'strong_password';
    END IF;
END
$$;

-- Права на создание схем не нужны: milk_app будет владельцем своих баз.
-- 2. Основная база ------------------------------------------------------------
SELECT 'CREATE DATABASE milk_supply OWNER milk_app ENCODING ''UTF8'' TEMPLATE template0'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'milk_supply')\gexec

-- 3. Тестовая база (для pytest; тесты сами создают/удаляют схему) --------------
SELECT 'CREATE DATABASE milk_supply_test OWNER milk_app ENCODING ''UTF8'' TEMPLATE template0'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'milk_supply_test')\gexec

-- 4. Явные привилегии (владелец и так имеет их, но явность не помешает) --------
GRANT ALL PRIVILEGES ON DATABASE milk_supply       TO milk_app;
GRANT ALL PRIVILEGES ON DATABASE milk_supply_test  TO milk_app;

\connect milk_supply
GRANT ALL ON SCHEMA public TO milk_app;

-- Расширения не обязательны. pg_trgm может пригодиться для полнотекстового поиска
-- по наименованиям поставщиков (закомментировано как пример).
-- CREATE EXTENSION IF NOT EXISTS pg_trgm;

\connect milk_supply_test
GRANT ALL ON SCHEMA public TO milk_app;

-- 5. Проверка ------------------------------------------------------------------
\connect milk_supply
SELECT current_database() AS database, current_user AS db_user, version() AS pg_version;
