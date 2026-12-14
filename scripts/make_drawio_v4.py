# -*- coding: utf-8 -*-
"""Обновляет .drawio под новые ч/б схемы (та же структура, что в Word)."""
from html import escape
from pathlib import Path

OUT = Path(r"C:\moloko\Документация\Приложения_Жабинский\drawio")
OUT.mkdir(parents=True, exist_ok=True)
BOX = "rounded=0;whiteSpace=wrap;html=1;fillColor=#FFFFFF;strokeColor=#000000;fontColor=#000000;fontSize=12;"
HEAD = "rounded=0;whiteSpace=wrap;html=1;fillColor=#E4E4E4;strokeColor=#000000;fontColor=#000000;fontSize=13;fontStyle=1;"
ELL = "ellipse;whiteSpace=wrap;html=1;fillColor=#FFFFFF;strokeColor=#000000;fontColor=#000000;fontSize=12;"
ACT = "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;html=1;outlineConnect=0;fillColor=#FFFFFF;strokeColor=#000000;fontColor=#000000;fontSize=12;"
EDGE = "edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;endArrow=open;strokeColor=#000000;fontColor=#000000;fontSize=11;"
EDGE_D = EDGE + "dashed=1;"


class Page:
    def __init__(self, name):
        self.name, self.cells, self.n = name, [], 0

    def box(self, label, x, y, w, h, style=BOX):
        self.n += 1
        cid = f"c{self.n}"
        self.cells.append(f'<mxCell id="{cid}" value="{escape(label)}" style="{style}" vertex="1" parent="1">'
                          f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return cid

    def edge(self, src, dst, label="", dashed=False):
        self.n += 1
        self.cells.append(f'<mxCell id="e{self.n}" value="{escape(label)}" style="{EDGE_D if dashed else EDGE}" '
                          f'edge="1" parent="1" source="{src}" target="{dst}">'
                          f'<mxGeometry relative="1" as="geometry"/></mxCell>')

    def xml(self):
        return (f'<diagram id="{escape(self.name)}" name="{escape(self.name)}">'
                '<mxGraphModel dx="1200" dy="800" grid="1" gridSize="10" guides="1" tooltips="1" '
                'connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1169" pageHeight="827" math="0" shadow="0">'
                '<root><mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(self.cells) + "</root></mxGraphModel></diagram>")


def save(name, pages):
    body = "".join(p.xml() for p in pages)
    (OUT / name).write_text('<mxfile host="app.diagrams.net" modified="2026-12-14T12:00:00.000Z" agent="Moloko" '
                            'version="24.0.0">' + body + "</mxfile>", encoding="utf-8")
    print(name)


def tbox(page, title, fields, x, y, w=230):
    label = "<b>" + title + "</b><br><br>" + "<br>".join(fields)
    return page.box(label, x, y, w, 42 + 17 * len(fields), HEAD if title == "raw_batches" else BOX)


# Б
p = Page("Оргструктура")
root = p.box("Директор филиала", 500, 40, 260, 50, HEAD)
depts = [("Отдел приёмки сырья", 50), ("Лаборатория качества", 320),
         ("Планово-экономический отдел", 590), ("Бухгалтерия", 860)]
ids = []
for label, x in depts:
    cid = p.box(label, x, 150, 210, 55)
    ids.append(cid)
    p.edge(root, cid)
for i, (label, x) in enumerate([("Приёмщики, весовщики", 50), ("Лаборанты", 320),
                                ("Экономисты", 590), ("Бухгалтеры", 860)]):
    cid = p.box(label, x, 270, 210, 45)
    p.edge(ids[i], cid)
save("Приложение_Б_Структура_организации.drawio", [p])

# Г
p1 = Page("IDEF0 A-0")
ctx = p1.box("A0<br>Учёт поставок<br>сырья", 470, 250, 280, 130, HEAD)
for label, y in [("ТТН и данные машины", 250), ("Молоко-сырьё", 300),
                 ("Данные лаборатории", 350), ("Заявка поставщика", 400)]:
    p1.edge(p1.box(label, 40, y - 18, 170, 36, "text;html=1;fontSize=11;"), ctx)
for label, x in [("СТБ 1598-2006", 430), ("Договоры и цены", 540), ("Регламент приёмки", 650)]:
    p1.edge(p1.box(label, x, 60, 150, 40, "text;html=1;fontSize=11;"), ctx)
for label, y in [("Акт приёмки", 250), ("Квитанция", 300), ("Отчёты и аналитика", 350),
                 ("Данные для 1С и склада", 400)]:
    p1.edge(ctx, p1.box(label, 820, y - 18, 190, 36, "text;html=1;fontSize=11;"))
for label, x in [("Приёмщик, лаборант, экономист", 430), ("ИС, весы, лаборатория", 650)]:
    p1.edge(p1.box(label, x, 520, 210, 40, "text;html=1;fontSize=11;"), ctx)

p2 = Page("IDEF0 декомпозиция")
A = {}
blocks = [("A1 Принять партию", 40, 70), ("A2 Лабораторный анализ", 320, 70),
          ("A3 Определить сортность", 600, 70), ("A4 Рассчитать зачётный вес и стоимость", 40, 290),
          ("A5 Оформить акт и квитанцию", 320, 290), ("A6 Взаиморасчёты", 600, 290),
          ("A7 Отчётность и передача в 1С", 320, 500)]
for label, x, y in blocks:
    A[label.split()[0]] = p2.box(label, x, y, 240, 70, BOX)
for left, right, lab in [("A1", "A2", "данные партии"), ("A2", "A3", "показатели"),
                         ("A3", "A4", "сорт, вес"), ("A4", "A5", "зачётный вес"),
                         ("A5", "A6", "акт"), ("A6", "A7", "сумма")]:
    p2.edge(A[left], A[right], lab)
save("Приложение_Г_Функциональная_диаграмма_IDEF0.drawio", [p1, p2])

# Д
p = Page("Классы")
classes = [
    ("Поставщик", ["id : bigint", "name : varchar", "unp : varchar", "region : varchar"], 40, 40),
    ("Партия сырья", ["id : bigint", "batch_no : varchar", "supplier_id : bigint", "weight : numeric", "status : varchar"], 320, 40),
    ("Показатели качества", ["id : bigint", "batch_id : bigint", "name : varchar", "value : numeric"], 600, 40),
    ("Акт приёмки", ["id : bigint", "batch_id : bigint", "total_amount : numeric", "is_confirmed : bool"], 880, 40),
    ("Квитанция", ["id : bigint", "number : varchar", "amount : numeric"], 40, 340),
    ("Платёж", ["id : bigint", "supplier_id : bigint", "paid_amount : numeric", "debt_amount : numeric"], 320, 340),
    ("Пользователь", ["id : bigint", "login : varchar", "role : varchar", "totp_enabled : bool"], 600, 340),
    ("Партия продукции", ["id : bigint", "product_name : varchar", "quantity_kg : numeric"], 880, 340),
]
ids = {title: tbox(p, title, fields, x, y, 220) for title, fields, x, y in classes}
for a, b, label in [("Поставщик", "Партия сырья", "1 — 0..*"), ("Партия сырья", "Показатели качества", "1 — 0..*"),
                    ("Партия сырья", "Акт приёмки", "1 — 0..*"), ("Акт приёмки", "Квитанция", "1 — 0..*"),
                    ("Поставщик", "Платёж", "1 — 0..*"), ("Пользователь", "Партия сырья", "создаёт"),
                    ("Партия сырья", "Партия продукции", "0..* — 0..*")]:
    p.edge(ids[a], ids[b], label)
save("Приложение_Д_Диаграмма_классов.drawio", [p])

# Е
p = Page("Прецеденты")
p.box("Система учёта поставок сырья", 280, 30, 560, 36, "text;html=1;fontSize=13;fontStyle=1;")
uses = [("Войти в систему / 2FA", 300, 90), ("Оставить заявку на доступ", 300, 170),
        ("Принять партию", 300, 250), ("Ввести показатели качества", 300, 330),
        ("Определить сортность", 300, 410), ("Оформить акт и квитанцию", 540, 90),
        ("Рассчитать зачётный вес", 540, 170), ("Провести платёж", 540, 250),
        ("Построить отчёт", 540, 330), ("Управлять пользователями", 540, 410)]
uids = {}
for label, x, y in uses:
    uids[label] = p.box(label, x, y, 220, 50, ELL)
actors = [("Приёмщик", 60, 200), ("Лаборант", 60, 400), ("Пользователь", 60, 600),
          ("Экономист", 860, 200), ("Бухгалтер", 860, 400), ("Руководитель", 860, 600)]
aids = {name: p.box(name, x, y, 90, 60, ACT) for name, x, y in actors}
for actor_name, uc in [("Приёмщик", "Принять партию"), ("Приёмщик", "Оформить акт и квитанцию"),
                       ("Приёмщик", "Рассчитать зачётный вес"), ("Лаборант", "Ввести показатели качества"),
                       ("Лаборант", "Определить сортность"), ("Пользователь", "Войти в систему / 2FA"),
                       ("Пользователь", "Оставить заявку на доступ"), ("Экономист", "Оформить акт и квитанцию"),
                       ("Экономист", "Рассчитать зачётный вес"), ("Бухгалтер", "Провести платёж"),
                       ("Бухгалтер", "Построить отчёт"), ("Руководитель", "Построить отчёт"),
                       ("Руководитель", "Управлять пользователями")]:
    p.edge(aids[actor_name], uids[uc])
p.edge(uids["Ввести показатели качества"], uids["Определить сортность"], "«include»", dashed=True)
save("Приложение_Е_Диаграмма_прецедентов.drawio", [p])

# Ж
p = Page("Последовательность")
actors = ["Приёмщик", "Система", "Лаборатория", "Экономист", "Бухгалтерия"]
ids = {name: p.box(name, 30 + i * 230, 30, 150, 45, HEAD) for i, name in enumerate(actors)}
for i, name in enumerate(actors):
    p.box("", 30 + i * 230 + 74, 75, 2, 560, "line;strokeWidth=2;html=1;dashed=1;")
messages = [("Приёмщик", "Система", "1. Создать партию (ТТН, вес)"),
            ("Система", "Лаборатория", "3. Передать партию"),
            ("Лаборатория", "Система", "4. Внести показатели"),
            ("Система", "Экономист", "6. Передать акт"),
            ("Экономист", "Система", "7. Подтвердить акт"),
            ("Система", "Бухгалтерия", "8. Сформировать квитанцию"),
            ("Бухгалтерия", "Система", "9. Зарегистрировать платёж"),
            ("Система", "Бухгалтерия", "10. Квитанция и реестр")]
for i, (src, dst, label) in enumerate(messages):
    p.edge(ids[src], ids[dst], label, dashed=(i == len(messages) - 1))
save("Приложение_Ж_Диаграмма_взаимодействия.drawio", [p])

# З — 3 листа
sheets = [
    ("З.1 Приёмка и лаборатория", [
        ("suppliers", ["id PK", "name", "unp", "region", "base_fat_percent", "base_price_per_kg"], 40, 90),
        ("raw_batches", ["id PK", "batch_no", "supplier_id FK", "norms_id FK", "arrival_datetime",
                         "physical_weight_kg", "grade", "credited_weight_kg", "status"], 320, 60),
        ("quality_indicators", ["id PK", "batch_id FK", "name", "value", "unit", "recorded_by FK"], 610, 60),
        ("quality_norms", ["id PK", "document", "norms"], 40, 360),
        ("acceptances", ["id PK", "doc_number", "batch_id FK", "supplier_id FK", "credited_weight_kg",
                         "total_amount", "is_confirmed"], 610, 330),
        ("receipts", ["id PK", "number", "batch_id FK", "supplier_id FK", "acceptance_id FK", "amount"], 320, 420),
        ("discrepancy_acts", ["id PK", "act_number", "batch_id FK", "kind", "reason", "status"], 610, 620),
    ], [("suppliers", "raw_batches", "1 — N"), ("raw_batches", "quality_indicators", "1 — N"),
        ("quality_norms", "raw_batches", "1 — N"), ("raw_batches", "acceptances", "1 — N"),
        ("suppliers", "acceptances", "1 — N"), ("acceptances", "receipts", "1 — N"),
        ("raw_batches", "receipts", "1 — N"), ("raw_batches", "discrepancy_acts", "1 — N")]),
    ("З.2 Расчёты, продукция, планы", [
        ("suppliers", ["id PK", "name", "region", "contract_number", "base_price_per_kg"], 40, 90),
        ("users", ["id PK", "login", "role"], 40, 360),
        ("settlements", ["id PK", "supplier_id FK", "period", "accrued_amount", "paid_amount", "debt_amount"], 320, 60),
        ("intake_plans", ["id PK", "supplier_id FK", "plan_date", "planned_weight_kg", "created_by FK"], 320, 350),
        ("shifts", ["id PK", "opened_at", "closed_at", "opened_by FK", "closed_by FK", "is_open"], 320, 620),
        ("products_batches", ["id PK", "batch_number", "product_name", "production_date", "quantity_kg"], 610, 60),
        ("raw_batch_product_batch", ["id PK", "raw_batch_id FK", "product_batch_id FK", "quantity_kg"], 610, 350),
        ("integration_log", ["id PK", "system", "operation", "entity_type", "entity_id", "status"], 610, 620),
        ("raw_batches (З.1)", ["id PK", "batch_no"], 610, 870),
    ], [("suppliers", "settlements", "1 — N"), ("suppliers", "intake_plans", "1 — N"),
        ("users", "shifts", "1 — N"), ("products_batches", "raw_batch_product_batch", "1 — N"),
        ("raw_batches (З.1)", "raw_batch_product_batch", "1 — N")]),
    ("З.3 Пользователи и доступ", [
        ("users", ["id PK", "login", "full_name", "role", "is_active", "totp_enabled"], 40, 90),
        ("role_permissions", ["role PK", "permission PK"], 40, 360),
        ("user_sessions", ["id PK", "jti", "user_id FK", "ip_address", "expires_at", "revoked_at"], 320, 60),
        ("login_events", ["id PK", "login", "user_id FK", "success", "ip_address"], 320, 350),
        ("user_notifications", ["id PK", "user_id FK", "email", "telegram_chat_id", "is_active"], 320, 620),
        ("password_resets", ["id PK", "user_id FK", "token_hash", "expires_at"], 320, 870),
        ("registration_requests", ["id PK", "full_name", "email", "desired_role", "status", "processed_by FK", "user_id FK"], 610, 60),
        ("audit_log", ["id PK", "user_id", "user_login", "action", "entity_type"], 610, 390),
        ("notification_feed", ["id PK", "user_id FK", "event", "subject"], 610, 650),
        ("batch_drafts", ["id PK", "user_id FK", "draft_key"], 610, 850),
    ], [("users", "user_sessions", "1 — N"), ("users", "login_events", "1 — N"),
        ("users", "user_notifications", "1 — N"), ("users", "password_resets", "1 — N"),
        ("users", "registration_requests", "1 — N"), ("users", "audit_log", "1 — N"),
        ("users", "notification_feed", "1 — N"), ("users", "batch_drafts", "1 — N"),
        ("users", "role_permissions", "1 — N")]),
]
pages = []
for name, tables, links in sheets:
    page = Page(name)
    ids = {}
    for title, fields, x, y in tables:
        label = "<b>" + title + "</b><br><br>" + "<br>".join(fields)
        ids[title] = page.box(label, x, y, 230, 42 + 17 * len(fields), HEAD if title == "raw_batches" else BOX)
    for src, dst, label in links:
        page.edge(ids[src], ids[dst], label)
    pages.append(page)
save("Приложение_З_Схема_базы_данных.drawio", pages)
for extra in ("Z_З_2.drawio", "Z_З_3.drawio"):
    path = OUT / extra
    if path.exists():
        path.unlink()
print("готово:", OUT)
