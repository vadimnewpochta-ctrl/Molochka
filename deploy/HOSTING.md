# Развёртывание на хостинге (VPS, Linux)

Приложению нужен **VPS с Linux** (Python + PostgreSQL), обычный «виртуальный хостинг
с PHP» не подойдёт: здесь свой процесс, база данных и миграции.

Минимальные требования: 2 vCPU, 2 ГБ RAM, 20 ГБ SSD, Ubuntu 22.04/24.04.

---

## Вариант 1. Docker Compose (рекомендуется)

На сервере:

```bash
apt update && apt install -y docker.io docker-compose-plugin git
git clone <адрес вашего репозитория> /opt/milk && cd /opt/milk

cat > .env <<'EOF'
POSTGRES_PASSWORD=длинный_пароль_базы
SECRET_KEY=случайная_строка_64_символа
ADMIN_LOGIN=admin
ADMIN_PASSWORD=сильный_пароль_администратора
SEED_DEMO=false
EOF

docker compose up -d --build
docker compose ps
curl -s http://127.0.0.1:8000/health
```

Приложение поднимется на порту 8000, миграции применятся автоматически.
Демо-данные на сервере отключаются (`SEED_DEMO=false`) — создаётся только администратор.

Обновление:

```bash
git pull && docker compose up -d --build
```

Резервная копия базы:

```bash
docker compose exec db pg_dump -U milk -Fc milk_supply > backup_$(date +%F).dump
```

---

## Вариант 2. Без Docker

```bash
apt install -y python3.12 python3.12-venv postgresql nginx
sudo -u postgres psql -c "CREATE ROLE milk LOGIN PASSWORD 'пароль';"
sudo -u postgres createdb -O milk milk_supply

cd /opt/milk
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # заполнить DATABASE_URL, SECRET_KEY, ADMIN_*, SEED_DEMO=false
alembic upgrade head

# systemd-служба
cat > /etc/systemd/system/milk.service <<'EOF'
[Unit]
Description=Milk supply web app
After=network.target postgresql.service

[Service]
WorkingDirectory=/opt/milk
EnvironmentFile=/opt/milk/.env
ExecStart=/opt/milk/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=always
User=www-data

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload && systemctl enable --now milk
```

---

## Домен и HTTPS

1. Направьте A-запись домена на IP сервера.
2. Установите nginx и получите сертификат:

```bash
apt install -y nginx certbot python3-certbot-nginx
cp deploy/nginx-linux.conf /etc/nginx/sites-available/milk
ln -s /etc/nginx/sites-available/milk /etc/nginx/sites-enabled/milk
# заменить milk.example.by на свой домен
nginx -t && systemctl reload nginx
certbot --nginx -d milk.example.by
```

Конфигурация `deploy/nginx-linux.conf` уже содержит проксирование, заголовки
безопасности и закрытый доступ к `/metrics`.

---

## После установки

| Проверка | Адрес |
|---|---|
| Интерфейс | `https://ваш-домен/ui` |
| Живость | `https://ваш-домен/health` |
| Документация API | `https://ваш-домен/docs` |
| Метрики | `https://ваш-домен/metrics` (только локально) |

Первые действия администратора:

1. Войти под `ADMIN_LOGIN` / `ADMIN_PASSWORD` из `.env`.
2. Сменить пароль: «Пользователи» → «Смена своего пароля».
3. Создать пользователей и назначить роли.
4. Заполнить поставщиков (вручную или «Импорт Excel»).
5. Настроить интеграции и уведомления в `.env`, перезапустить.
6. Настроить ежедневный `pg_dump` по cron и еженедельную проверку `scripts/verify_backup.py`.

## Что не переносить на сервер

- `pgdata/`, `backups/`, `.venv/`, `.env` — создаются/настраиваются на месте;
- `deploy/win_service.py`, `MilkService.exe`, `backup.ps1` — это для Windows-сервера;
- демо-данные — на сервере `SEED_DEMO=false`.
