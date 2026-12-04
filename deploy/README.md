# Эксплуатация приложения «Учёт поставок сырья»

Каталог содержит всё для промышленного запуска: служба Windows, автозапуск,
HTTPS, reverse-proxy и мониторинг.

> **Проверено на этой машине:** автозапуск при старте Windows (задача `MilkSupply`,
> от имени SYSTEM) поднимает приложение и отвечает `/health` = 200; HTTPS на порту
> 8443 с самоподписанным сертификатом проверен (`https://127.0.0.1:8443/health` → 200).
> Служба `MilkSupply` через pywin32 в этой среде не регистрируется из-за ограничений
> доступа — используйте автозапуск через Планировщик или установите службу в обычной
> консоли администратора.

---

## 1. Автозапуск через Планировщик задач (проверено)

```powershell
# от имени администратора — запуск при старте системы (SYSTEM)
powershell -ExecutionPolicy Bypass -File C:\moloko\deploy\install-autostart.ps1
```

Управление:

```powershell
Get-ScheduledTask -TaskName MilkSupply
Start-ScheduledTask -TaskName MilkSupply
Stop-ScheduledTask -TaskName MilkSupply
```

Удаление: `deploy\uninstall-autostart.ps1`.
Журнал работы: `C:\moloko\logs\service.log`.

Порт задаётся переменной окружения `MILK_PORT` (по умолчанию 8000).

---

## 2. Служба Windows (pywin32)

```powershell
powershell -ExecutionPolicy Bypass -File C:\moloko\deploy\install-service.ps1
```

Скрипт регистрирует службу `MilkSupply` (автозапуск, авторестарт 5/10/30 с) на базе
`deploy\win_service.py`. Удаление — `deploy\uninstall-service.ps1`.

> В среде разработки регистрация службы блокируется (нет доступа к SCM).
> На обычной машине запускайте консоль **от имени администратора**.

---

## 3. HTTPS

### Вариант А. Reverse-proxy nginx (рекомендуется)

1. Установить nginx, скопировать `deploy\nginx.conf` в `conf\milk.conf`.
2. Положить сертификат и ключ (сертификат предприятия или самоподписанный).
3. Проверить и перезагрузить: `nginx -t`, `nginx -s reload`.

Конфигурация уже содержит: редирект 80 → 443, TLS 1.2/1.3, защитные заголовки,
проксирование `/health`, `/metrics` (только локальная сеть), `/static` с кэшем.

### Вариант Б. HTTPS без прокси (uvicorn с сертификатом)

```powershell
# 1. Самоподписанный сертификат (тест)
powershell -ExecutionPolicy Bypass -File C:\moloko\deploy\make-cert.ps1

# 2. Экспорт ключа из PFX (openssl)
openssl pkcs12 -in "C:\moloko\deploy\certs\milk.pfx" -nocerts -nodes `
    -out "C:\moloko\deploy\certs\milk.key" -passin pass:milk-temp

# 3. Запуск
powershell -ExecutionPolicy Bypass -File C:\moloko\deploy\run_https.ps1
```

Приложение будет доступно по `https://<имя-сервера>:8443/ui`.
Самоподписанный сертификат вызывает предупреждение браузера — для эксплуатации
используйте сертификат удостоверяющего центра.

---

## 4. Мониторинг и алерты

Приложение отдаёт метрики Prometheus на `/metrics`:

- `milk_http_requests_total{method,endpoint,status}` — счётчик запросов;
- `milk_http_request_duration_seconds` — гистограмма длительности.

Файлы:

| Файл | Назначение |
|---|---|
| `deploy/prometheus.yml` | конфигурация сбора метрик (job `milk_app`, 15 с) |
| `deploy/alerts.yml` | правила: приложение недоступно, ошибки 5xx > 2 %, p95 > 1,5 с, нет запросов, серия ошибок интеграций, частые ручные повторы |
| `deploy/grafana-dashboard.json` | готовый дашборд: доступность, RPS, ошибки, p50/p95/p99, топ эндпоинтов, ошибки интеграций |

Порядок:

```bash
prometheus --config.file=deploy/prometheus.yml
# Grafana → Dashboards → Import → загрузить deploy/grafana-dashboard.json
```

Алерты рекомендуется направлять в почту или мессенджер через Alertmanager.

---

## 5. Регламент обслуживания

| Периодичность | Действие |
|---|---|
| Ежедневно 02:00 | резервное копирование (`backup.ps1` по Планировщику) |
| Еженедельно | проверка журнала интеграций и журнала аудита |
| Ежемесячно | проверка свободного места, ротация логов, анализ метрик |
| Ежеквартально | тестовое восстановление из копии на базе `milk_supply_test` |
| При обновлении | остановить службу → обновить код → `pip install -r requirements.txt` → `alembic upgrade head` → запустить службу |

Целевые показатели: доступность ≥ 99,5 % в часы приёмки, RPO ≤ 15 минут,
RTO ≤ 1 час (при включённом WAL-архивировании).

---

## 0. Служба Windows — реализовано и работает (MilkSupply)

Служба зарегистрирована и запущена на этом сервере: **`MilkSupply`**, тип запуска
«Автоматически», перезапуск при сбое 5/15/60 с.

Реализация: `deploy\MilkService.cs` → `deploy\MilkService.exe` (обёртка на C#,
запускает `python -m uvicorn` дочерним процессом и корректно останавливает его).
Лог: `C:\moloko\logs\service.log` (UTF-8).

NSSM и pywin32 на этой машине не подошли: NSSM 2.24 падает, pywin32-установщик
получает «Отказано в доступе». Вариант на C# собран штатным `csc.exe` и работает.

Управление:

```powershell
Get-Service MilkSupply
Restart-Service MilkSupply
Stop-Service MilkSupply
Start-Service MilkSupply
```

Переустановка (при необходимости):

```powershell
Stop-Service MilkSupply
sc.exe delete MilkSupply
csc /nologo /target:exe /out:C:\moloko\deploy\MilkService.exe `
    C:\moloko\deploy\MilkService.cs /r:System.ServiceProcess.dll
sc.exe create MilkSupply binPath= "C:\moloko\deploy\MilkService.exe" start= auto
sc.exe start MilkSupply
```

## 0.1 WAL-архивирование — включено

- `archive_mode = on`, `wal_level = replica`, `archive_timeout = 5min`;
- архив: `C:\Program Files\PostgreSQL\19\data\wal_archive`;
- проверено: `pg_stat_archiver` — 2 сегмента отправлено, ошибок 0.

Восстановление «на момент времени» (PITR): развернуть базовую копию, затем в
`postgresql.conf` указать `restore_command = 'copy "C:\...\wal_archive\%f" "%p"'`
и `recovery_target_time`, запустить PostgreSQL.