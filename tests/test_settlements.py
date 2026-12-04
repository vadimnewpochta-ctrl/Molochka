"""Тесты взаиморасчётов и прослеживаемости."""
import pytest


@pytest.mark.asyncio
async def test_settlements_flow(auth_headers, client):
    resp = await client.post("/api/suppliers", headers=auth_headers, json={
        "name": "КФХ «Расчёт»", "base_fat_percent": "3.5", "base_protein_percent": "3.0",
        "base_price_per_kg": "0.85", "region": "Сморгонский", "supplier_type": "farm",
    })
    sid = resp.json()["id"]

    resp = await client.post("/api/settlements", headers=auth_headers, json={
        "supplier_id": sid, "period": "2026-12", "payment_date": "2026-12-05",
        "doc_number": "2026-П-001", "accrued_amount": "1000.00", "paid_amount": "600.00",
    })
    assert resp.status_code == 201, resp.text
    sid_settle = resp.json()["id"]

    resp = await client.get("/api/settlements/summary", headers=auth_headers, params={"supplier_id": sid})
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 1
    # Начислено берётся из актов приёмки (их пока нет), выплачено — из платежей 600 BYN.
    assert rows[0]["paid_amount"] == 600.00
    assert rows[0]["debt_amount"] == -600.00

    resp = await client.get("/api/settlements", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["total"] >= 1


@pytest.mark.asyncio
async def test_traceability(auth_headers, client):
    resp = await client.post("/api/suppliers", headers=auth_headers, json={
        "name": "ФХ «След»", "base_fat_percent": "3.5", "base_protein_percent": "3.0",
        "base_price_per_kg": "0.85", "region": "Сморгонский", "supplier_type": "farm",
    })
    sid = resp.json()["id"]

    resp = await client.post("/api/batches", headers=auth_headers, json={
        "supplier_id": sid, "machine_number": "ТР1", "batch_no": "2026-ТР-1",
        "arrival_datetime": "2026-12-03T11:00:00", "declared_weight_kg": 500, "physical_weight_kg": 500,
    })
    bid = resp.json()["id"]

    resp = await client.post("/api/products-batches", headers=auth_headers, json={
        "batch_number": "2026-ПРОД-001", "product_name": "Молоко 3.2% 1л",
        "production_date": "2026-12-03", "quantity_kg": "400", "raw_batch_ids": [bid],
    })
    assert resp.status_code == 201, resp.text
    pbid = resp.json()["id"]

    resp = await client.get(f"/api/products-batches/traceability/{bid}", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["raw_batch"]["id"] == bid
    assert len(data["product_batches"]) >= 1


@pytest.mark.asyncio
async def test_audit_log_append_only(auth_headers, client, db_session):
    """Триггер audit_log запрещает UPDATE/DELETE."""
    from sqlalchemy import text
    from sqlalchemy.exc import StatementError

    # INSERT записи
    await db_session.execute(text(
        "INSERT INTO audit_log (action, entity_type, entity_id) VALUES ('test', 'tests', '1')"
    ))
    await db_session.commit()

    # UPDATE должен быть отклонён
    with pytest.raises(Exception):
        await db_session.execute(text("UPDATE audit_log SET action = 'hacked' WHERE action = 'test'"))
        await db_session.commit()


@pytest.mark.asyncio
async def test_qr_svg(auth_headers, client):
    resp = await client.post("/api/suppliers", headers=auth_headers, json={
        "name": "ФХ «QR»", "base_fat_percent": "3.5", "base_protein_percent": "3.0",
        "base_price_per_kg": "0.85", "region": "Сморгонский", "supplier_type": "farm",
    })
    sid = resp.json()["id"]
    resp = await client.post("/api/batches", headers=auth_headers, json={
        "supplier_id": sid, "machine_number": "QR1", "batch_no": "2026-QR-1",
        "arrival_datetime": "2026-12-03T12:00:00", "declared_weight_kg": 100, "physical_weight_kg": 100,
    })
    bid = resp.json()["id"]
    resp = await client.get(f"/api/batches/{bid}/qr.svg", headers=auth_headers)
    assert resp.status_code == 200
    assert "svg" in resp.headers["content-type"]
    resp = await client.get(f"/api/batches/{bid}/qr.png", headers=auth_headers)
    assert resp.status_code == 200
    assert "png" in resp.headers["content-type"]