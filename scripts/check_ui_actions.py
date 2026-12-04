"""Проверка всех действий интерфейса: POST-эндпоинты, права, результат.

Запуск:  python scripts/check_ui_actions.py [http://127.0.0.1:8000]
Печатает таблицу: действие -> код -> сообщение (успех/ошибка) -> проверка в БД.
"""
from __future__ import annotations

import os

import http.cookiejar
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
PASS, FAIL = "OK  ", "FAIL"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401
        return None


class Client:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), NoRedirect()
        )
        self.csrf = ""

    def call(self, method: str, path: str, data: dict[str, Any] | None = None,
             json_body: dict[str, Any] | None = None) -> tuple[int, str, str]:
        body = None
        headers: dict[str, str] = {}
        if json_body is not None:
            body = json.dumps(json_body).encode()
            headers["Content-Type"] = "application/json"
        elif data is not None:
            body = urllib.parse.urlencode(data, doseq=True).encode()
        if self.csrf:
            headers["X-CSRF-Token"] = self.csrf
        req = urllib.request.Request(BASE + path, data=body, method=method, headers=headers)
        try:
            resp = self.opener.open(req)
            return resp.status, resp.headers.get("Location") or "", resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers.get("Location") or "", exc.read().decode("utf-8", "replace")

    def login(self, username: str, password: str) -> int:
        status, _, _ = self.call("POST", "/ui/login", {"username": username, "password": password})
        for cookie in self.jar:
            if cookie.name == "milk_csrf":
                self.csrf = cookie.value
        return status


def flash(client: Client, path: str) -> tuple[str, str]:
    """Читает страницу и вытаскивает сообщение из alert-блока."""
    _, _, html = client.call("GET", path)
    for marker in ("alert-ok", "alert-err", "alert-warn"):
        idx = html.find(marker)
        if idx != -1:
            chunk = html[idx: idx + 800]
            start = chunk.find(">", chunk.find("</i>") if "</i>" in chunk else 0)
            text = chunk[chunk.rfind("</i>") + 4:] if "</i>" in chunk else chunk
            text = text.split("</div>")[0]
            text = " ".join(text.replace("<div>", " ").split())
            return ("ok" if marker == "alert-ok" else "err"), text[:160]
    return "", ""


def check(name: str, client: Client, method: str, path: str,
          data: dict[str, Any] | None = None, expect: tuple[int, ...] = (200, 303)) -> bool:
    status, location, body = client.call(method, path, data)
    ok = status in expect
    detail = ""
    if ok and location:
        kind, text = flash(client, location.split("?")[0])
        detail = f"[{kind}] {text}" if text else ""
    elif not ok:
        detail = body[:160].replace("\n", " ")
    print(f"{PASS if ok else FAIL} {name:<38} {status} {detail}")
    return ok


def main() -> int:
    admin = Client()
    print("вход:", admin.login("admin", os.getenv("ADMIN_PASSWORD", "admin123")))
    problems = 0

    # --- Пользователи ---
    _, _, body = admin.call("GET", "/api/users")
    users = json.loads(body)["items"]
    lab = next(u for u in users if u["login"] == "lab")
    receiver = next(u for u in users if u["login"] == "receiver")

    original_name = lab["full_name"]
    if not check("пользователь: изменить ФИО и роль", admin, "POST", f"/ui/users/{lab['id']}",
                 {"csrf_token": admin.csrf, "full_name": "Лаборант Проверка", "role": "lab", "password": ""}):
        problems += 1
    _, _, body = admin.call("GET", "/api/users")
    now = next(u for u in json.loads(body)["items"] if u["id"] == lab["id"])
    good = now["full_name"] == "Лаборант Проверка"
    print(f"{PASS if good else FAIL} {'  → ФИО изменилось в БД':<38} {now['full_name']}")
    problems += 0 if good else 1
    # вернуть обратно
    admin.call("POST", f"/ui/users/{lab['id']}",
               {"csrf_token": admin.csrf, "full_name": original_name, "role": "lab", "password": ""})

    if not check("пользователь: блокировка", admin, "POST", f"/ui/users/{receiver['id']}/toggle",
                 {"csrf_token": admin.csrf}):
        problems += 1
    admin.call("POST", f"/ui/users/{receiver['id']}/toggle", {"csrf_token": admin.csrf})

    if not check("пользователь: смена пароля (свой)", admin, "POST", "/ui/profile/password",
                 {"csrf_token": admin.csrf, "old_password": os.getenv("ADMIN_PASSWORD", "admin123"), "new_password": os.getenv("ADMIN_PASSWORD", "admin123")}):
        problems += 1

    # --- Роли / права ---
    _, _, body = admin.call("GET", "/api/roles/permissions")
    parsed = json.loads(body) if body.strip() else []
    roles = parsed if isinstance(parsed, list) else parsed.get("items", [])
    if roles:
        role = next((r for r in roles if r["role"] == "lab"), roles[0])
        perms = list(role["permissions"])
        if not check("роли: сохранить матрицу прав", admin, "POST", f"/ui/roles/{role['role']}/permissions",
                     {"csrf_token": admin.csrf, "permissions": perms}):
            problems += 1
        admin.call("POST", f"/ui/roles/{role['role']}/permissions",
                   {"csrf_token": admin.csrf, "permissions": perms})

    # --- Поставщики ---
    _, _, body = admin.call("GET", "/api/suppliers?limit=1")
    items = json.loads(body)["items"]
    if not items:
        admin.call("POST", "/ui/suppliers", {
            "csrf_token": admin.csrf, "name": "КФХ «Проверка интерфейса»",
            "unp": "190000009", "contract_number": "QA-1", "contract_date": "2026-12-01",
            "region": "Сморгонский", "supplier_type": "farm",
            "base_fat_percent": "3.5", "base_protein_percent": "3.0",
            "base_price_per_kg": "0,95", "phone": "", "address": "",
        })
        _, _, body = admin.call("GET", "/api/suppliers?limit=1")
        items = json.loads(body)["items"]
    supplier = items[0]
    if not check("поставщик: изменить карточку", admin, "POST", f"/ui/suppliers/{supplier['id']}",
                 {"csrf_token": admin.csrf, "name": supplier["name"], "region": supplier.get("region") or "Сморгонский",
                  "unp": supplier.get("unp") or "", "contract_no": supplier.get("contract_no") or "",
                  "base_fat": supplier.get("base_fat") or "3.6", "base_protein": supplier.get("base_protein") or "3.1",
                  "settlement_days": supplier.get("settlement_days") or 10}):
        problems += 1

    # --- Приёмка ---
    if not check("приёмка: создать партию", admin, "POST", "/ui/receiving",
                 {"csrf_token": admin.csrf, "supplier_id": supplier["id"], "machine_number": "ТЕСТ777",
                  "batch_no": "QA-0001", "declared_weight_kg": "5000", "physical_weight_kg": "4980",
                  "arrival_datetime": "", "weight_source": "manual"}):
        problems += 1
    _, _, body = admin.call("GET", "/api/batches?q=QA-0001")
    created = json.loads(body)["items"]
    if created:
        batch = created[0]
        if not check("лаборатория: качество", admin, "POST", f"/ui/lab/{batch['id']}/quality",
                     {"csrf_token": admin.csrf, "fat_percent": "3.62", "protein_percent": "3.12",
                      "density": "1028", "acidity": "17.5", "temperature": "6.5", "freezing_point": "-0.53",
                      "somatic_cells": "280000", "kmafanm": "95000", "organoleptics": "ok", "added_water": "no"}):
            problems += 1
        if not check("лаборатория: ручной сорт", admin, "POST", f"/ui/lab/{batch['id']}/grade",
                     {"csrf_token": admin.csrf, "grade": "высший", "reason": "проверка интерфейса"}):
            problems += 1

        # --- Акт: подтвердить / скорректировать ---
        _, _, body = admin.call("GET", f"/api/acceptances?batch_id={batch['id']}")
        accs = json.loads(body).get("items", [])
        if accs:
            acc_id = accs[0]["id"]
            if not check("акт: подтвердить", admin, "POST", f"/ui/economics/acceptances/{acc_id}/confirm",
                         {"csrf_token": admin.csrf}):
                problems += 1
            if not check("акт: корректировка суммы", admin, "POST", f"/ui/economics/acceptances/{acc_id}/adjust",
                         {"csrf_token": admin.csrf, "total_amount": "1000", "reason": "проверка интерфейса"}):
                problems += 1

        # --- Расхождения ---
        if not check("расхождение: создать", admin, "POST", "/ui/economics/discrepancies",
                     {"csrf_token": admin.csrf, "batch_id": batch["id"], "kind": "quantity",
                      "reason": "проверка интерфейса", "declared_value": "5000", "actual_value": "4980", "decision": "принять"}):
            problems += 1
        _, _, body = admin.call("GET", "/api/discrepancies?limit=5")
        acts = json.loads(body).get("items", [])
        mine = [a for a in acts if a.get("batch_id") == batch["id"] and a.get("status") == "open"]
        if mine:
            if not check("расхождение: закрыть", admin, "POST",
                         f"/ui/economics/discrepancies/{mine[0]['id']}/resolve",
                         {"csrf_token": admin.csrf, "decision": "accepted",
                          "comment": "проверка интерфейса"}):
                problems += 1

    # --- Взаиморасчёты ---
    if not check("взаиморасчёты: платёж", admin, "POST", "/ui/economics/settlements",
                 {"csrf_token": admin.csrf, "supplier_id": supplier["id"], "period": "2026-12",
                  "payment_date": "2026-12-04", "doc_number": "QA-PAY-1", "accrued_amount": "0", "paid_amount": "100"}):
        problems += 1
    _, _, body = admin.call("GET", f"/api/settlements?supplier_id={supplier['id']}&limit=5")
    st_items = json.loads(body).get("items", [])
    paid = [s for s in st_items if str(s.get("paid_amount")) in ("100.00", "100", "100.0")]
    if paid:
        if not check("взаиморасчёты: удалить платёж", admin, "POST",
                     f"/ui/economics/settlements/{paid[0]['id']}/delete",
                     {"csrf_token": admin.csrf}):
            problems += 1

    # --- Нормы ---
    _, _, body = admin.call("GET", "/api/norms?limit=1")
    norms = json.loads(body).get("items", [])
    norm_payload = {"csrf_token": admin.csrf, "name": "СТБ 1598-2006 QA",
                    "document": "СТБ 1598-2006", "effective_from": "2026-12-04",
                    "norms_json": json.dumps(norms[0]["norms"] if norms else {"grades": [], "criteria": {}}, ensure_ascii=False)}
    if not check("нормы: новая версия", admin, "POST", "/ui/norms", norm_payload):
        problems += 1

    # --- Продукция ---
    if not check("продукция: создать партию", admin, "POST", "/ui/production",
                 {"csrf_token": admin.csrf, "product_name": "Молоко 3,2% QA", "batch_number": "PRD-QA-1",
                  "production_date": "2026-12-03", "line": "линия 1", "quantity_kg": "1000", "raw_batch_ids": str(batch["id"]) if created else "",
                  }):
        problems += 1

    # --- Интеграции ---
    _, _, body = admin.call("GET", "/api/integration-log?limit=1")
    logs = json.loads(body).get("items", [])
    if logs and logs[0].get("status") in ("failed", "pending"):
        if not check("интеграция: повтор отправки", admin, "POST",
                     f"/ui/integrations/{logs[0]['id']}/resend", {"csrf_token": admin.csrf}):
            problems += 1
    else:
        print(f"{PASS} {'интеграция: повтор отправки':<38} пропущено (нет неудачных обменов)")

    # --- Права: чужой раздел ---
    labc = Client()
    labc.login("lab", "demo12345")
    status, _, _ = labc.call("GET", "/ui/users")
    good = status == 403
    print(f"{PASS if good else FAIL} {'RBAC: лаборант не видит пользователей':<38} {status}")
    problems += 0 if good else 1

    print("-" * 72)
    print(f"ПРОБЛЕМ: {problems}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
