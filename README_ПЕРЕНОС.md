# Как перенести проект на другой компьютер

Внутри архива — полный исходный код сайта «Учёт поставок сырья», документация
(приложения А–М и Н), скриншоты и история переписки.

## 1. Что нужно установить

- Python 3.12+ (проверено на 3.15);
- PostgreSQL 16+ (проверено на 19);
- Node.js не обязателен: Bootstrap и иконки лежат локально в `app/static/vendor`.

## 2. Быстрый запуск

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# открыть .env и заполнить DATABASE_URL, SECRET_KEY, ADMIN_PASSWORD
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Открыть http://127.0.0.1:8000/ui

## 3. База данных

- строка подключения задаётся в `.env` (`DATABASE_URL`);
- миграции: `alembic upgrade head`;
- резервные копии: раздел «Резервные копии» или `scripts/send_backup.py`;
- восстановление: распаковать ZIP и выполнить `psql -U milk_app -d milk_supply -f milk_supply_YYYY-MM-DD.sql`.

## 4. Служба Windows и туннель

- `deploy/install_service.ps1` — установка службы `MilkSupply`;
- `deploy/healthcheck.ps1` — проверка и перезапуск;
- `deploy/HOSTING.md` — развёртывание на сервере с HTTPS.

## 5. Документация

- `Документация/Приложения_Жабинский/` — 12 отдельных файлов А–М + Н (скриншоты);
- `Документация/Переписка/История_переписки.docx` — вся история работы над проектом;
- `Документация/Переписка/session.v4.jsonl.zstd` — исходный журнал сессии.

## 6. Важно

- файл `.env` в архив **не включён** (в нём пароли и ключи) — создайте свой из `.env.example`;
- база данных и резервные копии в архив не входят;
- пароли пользователей хранятся в базе в виде хешей Argon2id.

## 7. Проверка после переноса

```powershell
pytest -q          # 26 тестов
```

Ожидаемый результат: `26 passed`.
