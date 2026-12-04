"""Нагрузочная проверка пиковой приёмки (до 310 т/сутки, 50–70 машин).

Создаёт N партий и вводит по ним качество через REST API, измеряет задержки.
Требование ТЗ: отклик интерфейса приёмщика — не более 2 секунд.

Запуск (приложение должно быть запущено на 127.0.0.1:8000):
    python scripts/load_test.py --batches 60
"""
from __future__ import annotations

import argparse
import asyncio
import statistics
import time
from datetime import datetime, timedelta

import httpx

BASE = "http://127.0.0.1:8000"

MACHINES = ["А123ВС", "А456ВМ", "В789КМ", "Н001СБ", "В234КМ", "Е777ЕР", "К555КХ", "М321НО"]


async def main(count: int) -> None:
    async with httpx.AsyncClient(base_url=BASE, timeout=30) as client:
        login = await client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        login.raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        suppliers = (await client.get("/api/suppliers?limit=20", headers=headers)).json()["items"]
        if not suppliers:
            print("Нет поставщиков — сначала выполните scripts/reset_demo.py")
            return
        supplier_id = suppliers[0]["id"]

        created: list[int] = []
        latencies_batch: list[float] = []
        latencies_quality: list[float] = []
        errors = 0
        base_dt = datetime(2026, 12, 3, 8, 0, 0)

        print(f"Создание {count} партий и ввод качества…")
        started = time.perf_counter()
        for i in range(count):
            payload = {
                "supplier_id": supplier_id,
                "machine_number": f"{MACHINES[i % len(MACHINES)]}",
                "batch_no": f"LOAD-{i + 1:04d}",
                # Время прибытия различается по машинам — так же, как в реальной приёмке
                "arrival_datetime": (base_dt + timedelta(minutes=i * 2)).isoformat(),
                "declared_weight_kg": 5000,
                "physical_weight_kg": 4980,
            }
            t0 = time.perf_counter()
            resp = await client.post("/api/batches", headers=headers, json=payload)
            latencies_batch.append(time.perf_counter() - t0)
            if resp.status_code not in (200, 201):
                errors += 1
                if errors <= 3:
                    print("  ошибка создания:", resp.status_code, resp.text[:160])
                continue
            batch_id = resp.json()["id"]
            created.append(batch_id)

            quality = {
                "fat_percent": 3.5 + (i % 5) * 0.05,
                "protein_percent": 3.0 + (i % 4) * 0.05,
                "density": 1028,
                "acidity": 17,
                "temperature": 4,
                "purity_group": 1,
                "somatic_cells": 250000,
                "kmafanm": 80000,
                "organoleptic": "чистый",
            }
            t1 = time.perf_counter()
            qresp = await client.post(f"/api/batches/{batch_id}/quality", headers=headers, json=quality)
            latencies_quality.append(time.perf_counter() - t1)
            if qresp.status_code != 200:
                errors += 1
                if errors <= 3:
                    print("  ошибка качества:", qresp.status_code, qresp.text[:160])

        elapsed = time.perf_counter() - started

        def stats(values: list[float]) -> str:
            if not values:
                return "нет данных"
            values_sorted = sorted(values)
            p95 = values_sorted[min(len(values_sorted) - 1, int(len(values_sorted) * 0.95))]
            return (f"среднее {statistics.mean(values) * 1000:.0f} мс, "
                    f"p95 {p95 * 1000:.0f} мс, максимум {max(values) * 1000:.0f} мс")

        print()
        print(f"Партий создано: {len(created)} из {count}, ошибок: {errors}")
        print(f"Общее время: {elapsed:.1f} с ({len(created) / elapsed:.1f} партий/с)")
        print(f"Регистрация партии (POST /api/batches): {stats(latencies_batch)}")
        print(f"Ввод качества (POST /quality):          {stats(latencies_quality)}")

        total_weight = len(created) * 4980 / 1000
        print(f"Суммарный объём за прогон: {total_weight:.0f} т")

        limit_ms = max(latencies_batch + latencies_quality) * 1000 if (latencies_batch or latencies_quality) else 0
        print()
        print("Требование ТЗ (отклик ≤ 2 с):", "ВЫПОЛНЕНО" if limit_ms <= 2000 else "НЕ ВЫПОЛНЕНО",
              f"(максимум {limit_ms:.0f} мс)")
        print("Примечание: после прогона выполните python scripts/reset_demo.py, "
              "чтобы убрать тестовые партии.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--batches", type=int, default=60, help="количество партий (машин)")
    args = parser.parse_args()
    asyncio.run(main(args.batches))
