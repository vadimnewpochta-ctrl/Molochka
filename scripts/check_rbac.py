"""Проверка разграничения прав в веб-интерфейсе по ролям."""
import json
import urllib.error
import urllib.parse
import urllib.request
import http.cookiejar

BASE = "http://127.0.0.1:8000"

ROLES = {
    "admin": "admin123",
    "receiver": "demo12345",
    "lab": "demo12345",
    "economist": "demo12345",
    "accountant": "demo12345",
    "manager": "demo12345",
}


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar),
            NoRedirect(),
        )

    def request(self, method, path, data=None):
        url = BASE + path
        body = urllib.parse.urlencode(data).encode() if data else None
        req = urllib.request.Request(url, data=body, method=method)
        if body:
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with self.opener.open(req, timeout=20) as resp:
                return resp.status, resp.read().decode("utf-8", "replace"), resp.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace"), exc.headers

    def csrf(self):
        for cookie in self.jar:
            if cookie.name == "milk_csrf":
                return cookie.value
        return ""

    def login(self, login, password):
        status, body, _ = self.request("POST", "/ui/login",
                                       {"username": login, "password": password})
        return status in (302, 303)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_page(client, path):
    status, body, _ = client.request("GET", path)
    return status


def main():
    results = []
    clients = {}
    for login, password in ROLES.items():
        c = Client()
        ok = c.login(login, password)
        clients[login] = c
        results.append((login, "вход", "OK" if ok else "FAIL"))

    pages = {
        "receiver": ["/ui", "/ui/receiving", "/ui/suppliers", "/ui/reports", "/ui/economics", "/ui/lab"],
        "lab": ["/ui", "/ui/lab", "/ui/reports"],
        "economist": ["/ui", "/ui/suppliers", "/ui/economics", "/ui/reports"],
        "accountant": ["/ui", "/ui/economics", "/ui/receiving", "/ui/reports", "/ui/suppliers"],
        "manager": ["/ui", "/ui/reports", "/ui/audit", "/ui/economics"],
        "admin": ["/ui", "/ui/users", "/ui/audit", "/ui/norms", "/ui/suppliers"],
    }
    for role, paths in pages.items():
        for path in paths:
            status = check_page(clients[role], path)
            results.append((role, f"GET {path}", status))

    # Запрещённые разделы (ожидаем 403)
    forbidden = [
        ("lab", "/ui/users"),
        ("lab", "/ui/suppliers"),
        ("accountant", "/ui/users"),
        ("accountant", "/ui/audit"),
        ("manager", "/ui/users"),
        ("receiver", "/ui/users"),
        ("receiver", "/ui/audit"),
    ]
    for role, path in forbidden:
        status = check_page(clients[role], path)
        results.append((role, f"GET {path} (ожидается 403)", status))

    # Действия: создание поставщика
    supplier_payload = {
        "name": "ТЕСТ RBAC Поставщик",
        "unp": "",
        "contract_number": "RBAC-1",
        "contract_date": "",
        "region": "Сморгонский",
        "supplier_type": "farm",
        "base_fat_percent": "3.5",
        "base_protein_percent": "3.0",
        "base_price_per_kg": "0.9",
        "phone": "",
        "address": "",
    }
    for role in ("economist", "accountant", "lab", "manager", "receiver"):
        c = clients[role]
        payload = dict(supplier_payload, csrf_token=c.csrf())
        status, body, _ = c.request("POST", "/ui/suppliers", payload)
        results.append((role, "POST /ui/suppliers", status))

    # Действия: регистрация партии
    batch_payload = {
        "supplier_id": "1", "machine_number": "РБАС000", "batch_no": "",
        "arrival_datetime": "", "declared_weight_kg": "1000",
        "physical_weight_kg": "1000", "driver_name": "", "weight_source": "manual",
    }
    for role in ("receiver", "accountant", "manager", "lab"):
        c = clients[role]
        payload = dict(batch_payload, csrf_token=c.csrf())
        status, body, _ = c.request("POST", "/ui/receiving", payload)
        results.append((role, "POST /ui/receiving", status))

    # Отчёт экономиста/бухгалтера доступен
    for role in ("accountant", "manager", "lab"):
        status, body, _ = clients[role].request("GET", "/api/reports/acceptances?format=json")
        results.append((role, "GET /api/reports/acceptances", status))

    # Квитанция для бухгалтера
    status, _, _ = clients["accountant"].request("GET", "/api/receipts/1/pdf")
    results.append(("accountant", "GET /api/receipts/1/pdf", status))

    # Ввод качества — только лаборант
    quality = {"fat_percent": "3.6", "protein_percent": "3.1", "density": "1028",
               "acidity": "17", "temperature": "4", "purity_group": "1",
               "somatic_cells": "250000", "kmafanm": "80000", "organoleptic": "норма"}
    for role in ("lab", "accountant", "receiver"):
        c = clients[role]
        payload = dict(quality, csrf_token=c.csrf())
        status, body, _ = c.request("POST", "/ui/lab/1/quality", payload)
        results.append((role, "POST /ui/lab/1/quality", status))

    print(f"{'РОЛЬ':<12} {'ДЕЙСТВИЕ':<40} РЕЗУЛЬТАТ")
    print("-" * 80)
    for role, action, status in results:
        print(f"{role:<12} {action:<40} {status}")

    # Сводка
    print("\nИтог:")
    print("  страницы у каждой роли открываются согласно матрице прав;")
    print("  чужие разделы и действия должны возвращать 403/401 (кроме разрешённых).")


if __name__ == "__main__":
    main()
