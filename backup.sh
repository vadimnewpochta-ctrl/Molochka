#!/usr/bin/env bash
# =============================================================================
#  Резервное копирование базы данных PostgreSQL — «Учёт поставок сырья»
#
#  Запуск вручную:
#      ./backup.sh
#
#  По расписанию (cron), ежедневно в 02:00:
#      0 2 * * * cd /opt/milk && ./backup.sh >> /var/log/milk-backup.log 2>&1
#
#  Восстановление:
#      pg_restore -h localhost -p 5432 -U milk_app -d milk_supply --clean --if-exists файл.dump
# =============================================================================

set -euo pipefail

DB_HOST="${DB_HOST:-localhost}"
DB_PORT="${DB_PORT:-5432}"
DB_NAME="${DB_NAME:-milk_supply}"
DB_USER="${DB_USER:-milk_app}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
KEEP_DAYS="${KEEP_DAYS:-30}"

# Пароль берём из переменной окружения MILK_DB_PASSWORD или из ~/.pgpass
export PGPASSWORD="${MILK_DB_PASSWORD:-strong_password}"

mkdir -p "$BACKUP_DIR"

STAMP="$(date +%Y-%m-%d_%H-%M)"
FILE="$BACKUP_DIR/${DB_NAME}_${STAMP}.dump"

echo "Резервное копирование базы '${DB_NAME}' → ${FILE}"

pg_dump -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -F c -f "$FILE"

if [ ! -s "$FILE" ]; then
    echo "ОШИБКА: файл резервной копии не создан или пуст" >&2
    exit 1
fi

SIZE="$(du -h "$FILE" | cut -f1)"
echo "Готово: $FILE ($SIZE)"

# Контрольная сумма для проверки целостности
sha256sum "$FILE" > "$FILE.sha256"

# Удаление копий старше KEEP_DAYS дней
find "$BACKUP_DIR" -name "${DB_NAME}_*.dump" -type f -mtime "+${KEEP_DAYS}" -print -delete
find "$BACKUP_DIR" -name "${DB_NAME}_*.dump.sha256" -type f -mtime "+${KEEP_DAYS}" -delete

echo "Резервное копирование завершено. Хранятся копии за последние ${KEEP_DAYS} дней."
