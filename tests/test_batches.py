"""Тесты потока приёмки: партия → качество → сорт → акт → квитанция → 1С."""
import pytest


@pytest.mark.asyncio
async def test_supplier_create(auth_headers, client):
    resp = await client.post("/api/suppliers", headers=auth_headers, json={
        "name": "КФХ «Заря»", "unp": "590123456", "contract_number": "2026-001",
        "base_fat_percent": "3.5", "base_protein_percent": "3.0", "base_price_per_kg": "0.85",
        "region": "Сморгонский", "supplier_type": "farm",
    })
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["name"] == "КФХ «Заря»"
    assert data["unp"] == "590123456"
    return data["id"]


@pytest.mark.asyncio
async def test_supplier_list(auth_headers, client):
    """Список поставщиков доступен и содержит созданную запись (регрессия)."""
    await client.post("/api/suppliers", headers=auth_headers, json={
        "name": "КФХ «Список»", "unp": "590000777", "base_fat_percent": "3.5",
        "base_protein_percent": "3.0", "base_price_per_kg": "0.85",
        "region": "Сморгонский", "supplier_type": "farm",
    })
    resp = await client.get("/api/suppliers", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["total"] >= 1
    assert any(s["name"] == "КФХ «Список»" for s in data["items"])


@pytest.mark.asyncio
async def test_full_receiving_flow(auth_headers, client):
    # 1. Поставщик
    resp = await client.post("/api/suppliers", headers=auth_headers, json={
        "name": "КФХ «Нива»", "unp": "590654321", "contract_number": "2026-002",
        "base_fat_percent": "3.5", "base_protein_percent": "3.0", "base_price_per_kg": "0.90",
        "region": "Островецкий", "supplier_type": "farm",
    })
    assert resp.status_code == 201, resp.text
    supplier_id = resp.json()["id"]

    # 2. Партия
    resp = await client.post("/api/batches", headers=auth_headers, json={
        "supplier_id": supplier_id,
        "machine_number": "А123ВС",
        "batch_no": "2026-TEST-001",
        "arrival_datetime": "2026-12-03T08:15:00",
        "declared_weight_kg": 5200,
        "physical_weight_kg": 5200,
        "driver_name": "Иванов И.И.",
    })
    assert resp.status_code == 201, resp.text
    batch = resp.json()
    batch_id = batch["id"]
    assert batch["status"] == "lab_control"

    # 3. Качество
    resp = await client.post(f"/api/batches/{batch_id}/quality", headers=auth_headers, json={
        "fat_percent": 3.6, "protein_percent": 3.1, "density": 1028, "acidity": 17,
        "temperature": 4, "purity_group": 1, "somatic_cells": 250000, "kmafanm": 80000,
        "organoleptic": "чистый, без посторонних привкусов",
    })
    assert resp.status_code == 200, resp.text
    q = resp.json()
    assert q["batch_id"] == batch_id
    assert q["grade"] in ("экстра", "высший", "первый"), q
    assert q["credited_weight_kg"] is not None
    assert q["fat_kg"] is not None
    assert q["total_amount"] is not None

    # 4. Карточка партии — статус изменился
    resp = await client.get(f"/api/batches/{batch_id}", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] in ("accepted", "accepted_with_discrepancy")

    # 5. Акт приёмки
    resp = await client.get("/api/acceptances", headers=auth_headers, params={"batch_id": batch_id})
    assert resp.status_code == 200, resp.text
    accs = resp.json()
    assert accs["total"] >= 1
    acc_id = accs["items"][0]["id"]

    # 6. Корректировка суммы
    resp = await client.post(f"/api/acceptances/{acc_id}/adjust", headers=auth_headers, json={
        "manual_adjustment": -10.50, "reason": "Округление по договору",
    })
    assert resp.status_code == 200, resp.text

    # 7. Подтверждение
    resp = await client.post(f"/api/acceptances/{acc_id}/confirm", headers=auth_headers, json={"confirmed": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_confirmed"] is True

    # 8. Квитанция
    resp = await client.get("/api/receipts", headers=auth_headers, params={"batch_id": batch_id})
    assert resp.status_code == 200
    receipts = resp.json()
    assert receipts["total"] >= 1
    receipt_id = receipts["items"][0]["id"]

    resp = await client.get(f"/api/receipts/{receipt_id}", headers=auth_headers)
    assert resp.status_code == 200

    resp = await client.get(f"/api/receipts/{receipt_id}/pdf", headers=auth_headers)
    assert resp.status_code == 200
    assert "pdf" in resp.headers.get("content-type", "")

    # 9. Аудит записан
    resp = await client.get("/api/audit", headers=auth_headers, params={"entity_type": "raw_batches"})
    assert resp.status_code == 200
    assert resp.json()["total"] >= 1


@pytest.mark.asyncio
async def test_idempotency_batch(auth_headers, client):
    """Повторная регистрация с тем же Idempotency-Key возвращает сохранённый ответ."""
    resp = await client.post("/api/suppliers", headers=auth_headers, json={
        "name": "ФХ «Дружба»", "unp": "590111222", "base_fat_percent": "3.5",
        "base_protein_percent": "3.0", "base_price_per_kg": "0.80",
        "region": "Сморгонский", "supplier_type": "farm",
    })
    supplier_id = resp.json()["id"]

    payload = {
        "supplier_id": supplier_id, "machine_number": "В456КМ", "batch_no": "2026-IDEMP-1",
        "arrival_datetime": "2026-12-03T09:00:00", "declared_weight_kg": 3000, "physical_weight_kg": 3000,
    }
    headers = {**auth_headers, "Idempotency-Key": "test-key-001"}
    r1 = await client.post("/api/batches", headers=headers, json=payload)
    assert r1.status_code == 201, r1.text
    r2 = await client.post("/api/batches", headers=headers, json=payload)
    assert r2.status_code == 200, r2.text
    assert r2.json()["id"] == r1.json()["id"]


@pytest.mark.asyncio
async def test_rbac_receiver_cannot_lab(auth_headers, client):
    """Приёмщик не может вводить качество (нужны права lab)."""
    # Создаём пользователя-приёмщика
    resp = await client.post("/api/users", headers=auth_headers, json={
        "login": "receiver1", "password": "pass12345", "full_name": "Приёмщик Тест",
        "role": "receiver",
    })
    assert resp.status_code == 201, resp.text
    login = await client.post("/api/auth/login", json={"username": "receiver1", "password": "pass12345"})
    rec_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Поставщик + партия
    sresp = await client.post("/api/suppliers", headers=auth_headers, json={
        "name": "ФХ «РБAC»", "base_fat_percent": "3.5", "base_protein_percent": "3.0",
        "base_price_per_kg": "0.80", "region": "Сморгонский", "supplier_type": "farm",
    })
    bresp = await client.post("/api/batches", headers=rec_headers, json={
        "supplier_id": sresp.json()["id"], "machine_number": "РБAC1", "batch_no": "2026-RBAC-1",
        "arrival_datetime": "2026-12-03T10:00:00", "declared_weight_kg": 1000, "physical_weight_kg": 1000,
    })
    assert bresp.status_code == 201, bresp.text
    batch_id = bresp.json()["id"]

    # Приёмщик не может ввести качество
    qresp = await client.post(f"/api/batches/{batch_id}/quality", headers=rec_headers, json={
        "fat_percent": 3.5, "protein_percent": 3.0, "density": 1028, "acidity": 17,
        "temperature": 4, "purity_group": 1, "somatic_cells": 200000, "kmafanm": 50000,
        "organoleptic": "норма",
    })
    assert qresp.status_code == 403, qresp.text


@pytest.mark.asyncio
async def test_reports_list(auth_headers, client):
    resp = await client.get("/api/reports", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 6
    keys = [r["key"] for r in data]
    assert "acceptances" in keys
    assert "traceability" in keys


@pytest.mark.asyncio
async def test_report_acceptances_json(auth_headers, client):
    resp = await client.get("/api/reports/acceptances", headers=auth_headers, params={"format": "json"})
    assert resp.status_code == 200
    assert "title" in resp.json()


@pytest.mark.asyncio
async def test_report_unknown_key_404(auth_headers, client):
    resp = await client.get("/api/reports/nonexistent", headers=auth_headers)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_integration_log_list(auth_headers, client):
    resp = await client.get("/api/integration-log", headers=auth_headers)
    assert resp.status_code == 200
    assert "total" in resp.json()