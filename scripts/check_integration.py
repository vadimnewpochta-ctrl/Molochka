"""Проверка двустороннего обмена с 1С на мок-сервисе.

Проверяет:
1. исходящую передачу партии (успешный статус, GUID от 1С);
2. исходящую передачу акта приёмки;
3. входящий документ из 1С (создание партии);
4. идемпотентность входящего документа (повтор не создаёт дубль);
5. журнал интеграции.

Запуск (мок-сервис должен быть запущен на 127.0.0.1:9100):
    python scripts/check_integration.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MOCK_URL = "http://127.0.0.1:9100/documents"


async def main() -> None:
    from sqlalchemy import func, select

    from app.config import settings
    import app.config as config_module
    from app.db import SessionFactory
    from app.integrations.one_c import receive_from_1c, send_batch_to_1c
    from app.models import IntegrationLog, RawBatch, Supplier, User
    from app.schemas.misc import OneCInbound

    # Направляем интеграцию на мок-сервис
    config_module.settings.one_c_url = MOCK_URL
    config_module.settings.one_c_token = "mock-token"

    ok = True
    async with SessionFactory() as session:
        admin = await session.scalar(select(User).where(User.login == "admin"))
        batch = await session.scalar(select(RawBatch).order_by(RawBatch.id).limit(1))
        supplier = await session.scalar(select(Supplier).order_by(Supplier.id).limit(1))

        if batch is None or supplier is None:
            print("Нет данных для проверки: база пуста")
            return

        # 1. Исходящая передача партии
        entry = await send_batch_to_1c(session, batch, user=admin)
        await session.commit()
        print(f"1. Передача партии {batch.batch_no}: статус={entry.status}, "
              f"HTTP={entry.status_code}, GUID={(entry.response_payload or {}).get('guid')}")
        ok &= entry.status == "success"

        # 2. Исходящая передача акта
        if batch.acceptance is not None:
            from app.integrations.one_c import send_acceptance_to_1c

            entry2 = await send_acceptance_to_1c(session, batch.acceptance, user=admin)
            await session.commit()
            print(f"2. Передача акта {batch.acceptance.doc_number}: статус={entry2.status}, "
                  f"HTTP={entry2.status_code}")
            ok &= entry2.status == "success"
        else:
            print("2. Акт приёмки отсутствует — пропуск")

        # 3. Входящий документ из 1С: новая партия
        before = int(await session.scalar(select(func.count()).select_from(RawBatch)) or 0)
        payload = OneCInbound(
            type="batch",
            external_id="MOCK-1C-BATCH-001",
            data={
                "supplier_id": supplier.id,
                "batch_no": "2026-1C-001",
                "machine_number": "1С001АА",
                "arrival_datetime": "2026-12-03T09:30:00",
                "declared_weight_kg": 3200,
                "physical_weight_kg": 3180,
            },
        )
        entry3, result3 = await receive_from_1c(session, payload, user=admin)
        await session.commit()
        after = int(await session.scalar(select(func.count()).select_from(RawBatch)) or 0)
        print(f"3. Входящая партия из 1С: статус={entry3.status}, создано записей={after - before}, "
              f"batch_id={result3.get('batch_id')}")
        ok &= after - before == 1

        # 4. Идемпотентность: тот же документ повторно
        entry4, result4 = await receive_from_1c(session, payload, user=admin)
        await session.commit()
        after2 = int(await session.scalar(select(func.count()).select_from(RawBatch)) or 0)
        print(f"4. Повтор того же документа: replayed={result4.get('replayed')}, "
              f"записей всего={after2 - before} (ожидается 1)")
        ok &= (after2 - before) == 1

        # 5. Журнал интеграции
        total = int(await session.scalar(select(func.count()).select_from(IntegrationLog)) or 0)
        print(f"5. Записей в журнале интеграции: {total}")

    print("\nИТОГ:", "обмен работает" if ok else "ЕСТЬ ОШИБКИ")


if __name__ == "__main__":
    asyncio.run(main())
