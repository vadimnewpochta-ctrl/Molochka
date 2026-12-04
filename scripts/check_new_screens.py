"""Функциональная проверка новых экранов веб-интерфейса (PostgreSQL)."""
import http.cookiejar
import json
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8000"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), NoRedirect())

    def req(self, method, path, data=None):
        body = urllib.parse.urlencode(data, doseq=True).encode() if data else None
        req = urllib.request.Request(BASE + path, data=body, method=method)
        if body:
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with self.opener.open(req, timeout=25) as resp:
                return resp.status, resp.read().decode("utf-8", "replace"), resp.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace"), exc.headers

    def csrf(self):
        for c in self.jar:
            if c.name == "milk_csrf":
                return c.value
        return ""

    def login(self, user, password):
        return self.req("POST", "/ui/login", {"username": user, "password": password})[0]


def main():
    c = Client()
    print("вход:", c.login("admin", "admin123"))

    # 1. Партия продукции из сырьевой партии id=1
    st, body, _ = c.req("POST", "/ui/production", {
        "csrf_token": c.csrf(), "batch_number": "TEST-ПРОД-01",
        "product_name": "Молоко пастеризованное 3,2 %", "production_date": "2026-12-03",
        "line": "Линия №1", "quantity_kg": "4000", "raw_batch_ids": ["1"],
    })
    print("создание партии продукции:", st, "| в списке:", "TEST-ПРОД-01" in body)

    # 2. Прослеживаемость: продукция → сырьё и сырьё → продукция
    st, body, _ = c.req("GET", "/ui/traceability?product_batch_id=1")
    print("прослеживаемость продукция→сырьё:", st, "| сырьё найдено:", "Использованное сырьё" in body)
    st, body, _ = c.req("GET", "/ui/traceability?raw_batch_id=1")
    print("прослеживаемость сырьё→продукция:", st, "| продукция найдена:", "Продукция из этой партии" in body)

    # 3. Акт расхождения вручную + закрытие
    st, body, _ = c.req("POST", "/ui/economics/discrepancies", {
        "csrf_token": c.csrf(), "batch_id": "2", "kind": "quantity",
        "reason": "Тестовая недостача 40 кг", "declared_value": "4800 кг",
        "actual_value": "4760 кг", "decision": "",
    })
    print("создание акта расхождения:", st, "| сообщение:", "оформлен" in body)
    acts = json.loads(c.req("GET", "/api/discrepancies")[1])
    act_id = acts["items"][0]["id"] if acts.get("items") else None
    if act_id:
        st, body, _ = c.req("POST", f"/ui/economics/discrepancies/{act_id}/resolve",
                            {"csrf_token": c.csrf(), "decision": "Претензия принята"})
        print("закрытие акта:", st, "| закрыт:", "закрыт" in body)

    # 4. Новая версия нормативов
    norms = {
        "grades": ["экстра", "высший", "первый"],
        "criteria": {
            "экстра": {"protein_min": 3.0, "somatic_cells_max": 300000, "kmafanm_max": 100000},
            "высший": {"protein_min": 2.9, "somatic_cells_max": 500000, "kmafanm_max": 300000},
            "первый": {"protein_min": 2.8, "somatic_cells_max": 1000000, "kmafanm_max": 500000},
        },
        "mandatory": {"temperature_max": 12.0},
    }
    st, body, _ = c.req("POST", "/ui/norms", {
        "csrf_token": c.csrf(), "name": "Тестовая версия нормативов",
        "document": "СТБ 1598-2006", "effective_from": "2026-12-01",
        "effective_to": "", "norms_json": json.dumps(norms, ensure_ascii=False),
    })
    print("создание версии нормативов:", st, "| создана:", "Тестовая версия" in body)

    # 5. Редактирование поставщика
    st, body, _ = c.req("POST", "/ui/suppliers/1", {
        "csrf_token": c.csrf(), "name": "КФХ «Заря Сморгони»", "unp": "590123456",
        "contract_number": "2026-001-ИЗМ", "contract_date": "2026-01-15",
        "region": "Сморгонский", "supplier_type": "farm",
        "base_fat_percent": "3.55", "base_protein_percent": "3.05",
        "base_price_per_kg": "0.92", "phone": "+375 29 123-45-67",
        "address": "г. Сморгонь, ул. Ленина, 5",
    })
    print("редактирование поставщика:", st, "| обновлён:", "обновлена" in body)

    # 6. Редактирование пользователя и смена пароля
    st, body, _ = c.req("POST", "/ui/users/2", {
        "csrf_token": c.csrf(), "full_name": "Иван Петров (приёмщик)",
        "role": "receiver", "password": "",
    })
    print("редактирование пользователя:", st, "| обновлён:", "обновлена" in body)

    st, body, _ = c.req("POST", "/ui/profile/password", {
        "csrf_token": c.csrf(), "old_password": "admin123", "new_password": "admin123",
    })
    print("смена пароля (тот же пароль):", st, "| отклонено:", "совпадает" in body)

    # 7. Удаление записи взаиморасчёта
    st, body, _ = c.req("POST", "/ui/economics/settlements", {
        "csrf_token": c.csrf(), "supplier_id": "1", "period": "2026-12",
        "payment_date": "2026-12-03", "doc_number": "TEST-ПЛАТЁЖ-1",
        "accrued_amount": "1000", "paid_amount": "500", "note": "",
    })
    data = json.loads(c.req("GET", "/api/settlements?limit=50")[1])
    target = next((s["id"] for s in data["items"] if s["doc_number"] == "TEST-ПЛАТЁЖ-1"), None)
    if target:
        st, body, _ = c.req("POST", f"/ui/economics/settlements/{target}/delete", {"csrf_token": c.csrf()})
        print("удаление платежа:", st, "| удалён:", "удалена" in body)
    else:
        print("удаление платежа: запись не найдена")

    # 8. Права: бухгалтер не должен попасть на продукцию
    acc = Client()
    acc.login("accountant", "demo12345")
    print("бухгалтер /ui/production:", acc.req("GET", "/ui/production")[0], "(ожидается 403)")
    print("бухгалтер /ui/traceability:", acc.req("GET", "/ui/traceability")[0], "(ожидается 200)")


if __name__ == "__main__":
    main()
