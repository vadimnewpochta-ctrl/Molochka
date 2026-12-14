# -*- coding: utf-8 -*-
"""Создаёт редактируемые схемы .drawio для приложений (наша тема)."""
from html import escape
from pathlib import Path

OUT = Path(r"C:\moloko\Документация\Приложения_Жабинский\drawio")
OUT.mkdir(parents=True, exist_ok=True)

BOX = "rounded=1;whiteSpace=wrap;html=1;fillColor=#EAF3EE;strokeColor=#2F4F43;fontSize=12;arcSize=10;"
HEAD = "rounded=1;whiteSpace=wrap;html=1;fillColor=#D6E8DE;strokeColor=#2F4F43;fontSize=13;fontStyle=1;"
ELLIPSE = "ellipse;whiteSpace=wrap;html=1;fillColor=#EAF3EE;strokeColor=#2F4F43;fontSize=12;"
PLAIN = "text;html=1;align=center;verticalAlign=middle;fontSize=12;"
EDGE = "edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;endArrow=block;strokeColor=#374151;fontSize=11;"


class Page:
    def __init__(self, name):
        self.name = name
        self.cells = []
        self.n = 0

    def box(self, label, x, y, w, h, style=BOX):
        self.n += 1
        cid = f"c{self.n}"
        self.cells.append(
            f'<mxCell id="{cid}" value="{escape(label)}" style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return cid

    def edge(self, src, dst, label=""):
        self.n += 1
        self.cells.append(
            f'<mxCell id="e{self.n}" value="{escape(label)}" style="{EDGE}" edge="1" parent="1" '
            f'source="{src}" target="{dst}"><mxGeometry relative="1" as="geometry"/></mxCell>')

    def xml(self):
        return (f'<diagram id="{escape(self.name)}" name="{escape(self.name)}">'
                '<mxGraphModel dx="1200" dy="800" grid="1" gridSize="10" guides="1" tooltips="1" '
                'connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1169" pageHeight="827" math="0" shadow="0">'
                '<root><mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(self.cells) +
                "</root></mxGraphModel></diagram>")


def save(name, pages):
    body = "".join(page.xml() for page in pages)
    xml = ('<mxfile host="app.diagrams.net" modified="2026-12-14T12:00:00.000Z" agent="Moloko" '
           'version="24.0.0">' + body + "</mxfile>")
    path = OUT / name
    path.write_text(xml, encoding="utf-8")
    print(name, round(path.stat().st_size / 1024, 1), "КБ")


# ---------------- Б ----------------
p = Page("Оргструктура")
root = p.box("Директор филиала", 500, 40, 220, 50, HEAD)
depts = [("Отдел приёмки сырья", 60), ("Лаборатория качества", 330),
         ("Планово-экономический отдел", 600), ("Бухгалтерия", 870)]
for label, x in depts:
    cid = p.box(label, x, 160, 200, 60)
    p.edge(root, cid)
subs = [("Приёмщики, весовщики", 60), ("Лаборанты", 330), ("Экономисты", 600), ("Бухгалтеры", 870)]
dept_ids = [c[0] for c in p.cells if c.startswith("<mxCell id=\"c")][1:]
for i, (label, x) in enumerate(subs):
    cid = p.box(label, x, 300, 200, 50)
    p.edge(dept_ids[i], cid)
save("Приложение_Б_Структура_организации.drawio", [p])

# ---------------- Г ----------------
p1 = Page("IDEF0 A-0")
ctx = p1.box("A0<br>Учёт поставок сырья", 480, 240, 240, 120, HEAD)
i1 = p1.box("ТТН, молоко-сырьё", 60, 240, 170, 50, PLAIN)
i2 = p1.box("Данные лаборатории", 60, 330, 170, 50, PLAIN)
c1 = p1.box("СТБ 1598-2006", 360, 40, 180, 45, PLAIN)
c2 = p1.box("Договоры, цены", 560, 40, 180, 45, PLAIN)
m1 = p1.box("Персонал", 380, 540, 160, 45, PLAIN)
m2 = p1.box("ИС, оборудование", 580, 540, 200, 45, PLAIN)
o1 = p1.box("Акты, квитанции", 820, 240, 170, 50, PLAIN)
o2 = p1.box("Отчёты, платежи", 820, 330, 170, 50, PLAIN)
for src in (i1, i2, c1, c2, m1, m2):
    p1.edge(src, ctx)
for dst in (o1, o2):
    p1.edge(ctx, dst)

p2 = Page("IDEF0 декомпозиция")
a = {}
blocks = [("A1 Принять партию", 40, 60), ("A2 Лабораторный анализ", 300, 60),
          ("A3 Определить сортность", 560, 60), ("A4 Рассчитать вес и стоимость", 40, 240),
          ("A5 Оформить акт и квитанцию", 300, 240), ("A6 Взаиморасчёты", 560, 240),
          ("A7 Отчётность и 1С", 300, 420)]
for label, x, y in blocks:
    a[label.split()[0]] = p2.box(label, x, y, 220, 70)
for left, right in [("A1", "A2"), ("A2", "A3"), ("A3", "A4"), ("A4", "A5"), ("A5", "A6"), ("A6", "A7")]:
    p2.edge(a[left], a[right])
save("Приложение_Г_Функциональная_диаграмма_IDEF0.drawio", [p1, p2])

# ---------------- Д ----------------
p = Page("Классы")
classes = [
    ("Поставщик", "id<br>наименование<br>УНП<br>район<br>цена", 40, 40),
    ("Партия сырья", "id<br>номер<br>дата<br>вес<br>статус", 320, 40),
    ("Показатели качества", "жир<br>белок<br>кислотность<br>сорт", 600, 40),
    ("Акт приёмки", "номер<br>зачётный вес<br>сумма", 880, 40),
    ("Квитанция", "номер<br>дата<br>сумма", 40, 300),
    ("Платёж", "дата<br>сумма<br>назначение", 320, 300),
    ("Пользователь", "логин<br>роль<br>2FA", 600, 300),
    ("Партия продукции", "номер<br>вид<br>дата", 880, 300),
]
ids = {}
for title, fields, x, y in classes:
    ids[title] = p.box(f"<b>{title}</b><br><br>{fields}", x, y, 210, 130, HEAD if title == "Партия сырья" else BOX)
for src, dst, label in [("Поставщик", "Партия сырья", "1 — N"), ("Партия сырья", "Показатели качества", "1 — 1"),
                        ("Партия сырья", "Акт приёмки", "1 — N"), ("Акт приёмки", "Квитанция", "1 — N"),
                        ("Поставщик", "Платёж", "1 — N"), ("Пользователь", "Партия сырья", "создаёт"),
                        ("Партия сырья", "Партия продукции", "N — N")]:
    p.edge(ids[src], ids[dst], label)
save("Приложение_Д_Диаграмма_классов.drawio", [p])

# ---------------- Е ----------------
p = Page("Прецеденты")
p.box("Система учёта поставок сырья", 280, 40, 560, 40, HEAD)
uses = [("Войти / 2FA", 60, 120), ("Принять партию", 60, 220), ("Ввести качество", 60, 320),
        ("Определить сорт", 60, 420), ("Оформить акт", 360, 120), ("Провести платёж", 360, 220),
        ("Построить отчёт", 360, 320), ("Управлять пользователями", 360, 420)]
for label, x, y in uses:
    p.box(label, x, y, 170, 50, ELLIPSE)
actors = [("Приёмщик", 40, 260), ("Лаборант", 40, 420),
          ("Экономист", 720, 260), ("Бухгалтер", 720, 420)]
for label, x, y in actors:
    p.box(label, x, y, 170, 50, PLAIN)
save("Приложение_Е_Диаграмма_прецедентов.drawio", [p])

# ---------------- Ж ----------------
p = Page("Последовательность")
actors = [("Приёмщик", 30), ("Система", 250), ("Лаборатория", 470), ("Экономист", 690), ("Бухгалтерия", 910)]
lifelines = {}
for label, x in actors:
    lifelines[label] = p.box(label, x, 40, 150, 45, HEAD)
    p.box("│", x + 60, 95, 30, 560, "text;html=1;align=center;verticalAlign=top;fontSize=12;")
messages = [
    (30, "Приёмщик", "Система", "Создать партию"),
    (90, "Система", "Лаборатория", "Передать в лабораторию"),
    (150, "Лаборатория", "Система", "Внести показатели"),
    (210, "Система", "Экономист", "Передать акт"),
    (270, "Экономист", "Система", "Подтвердить"),
    (330, "Система", "Бухгалтерия", "Сформировать квитанцию"),
    (390, "Бухгалтерия", "Система", "Зарегистрировать платёж"),
]
for i, (y, src, dst, label) in enumerate(messages):
    p.n += 1
    p.cells.append(
        f'<mxCell id="m{i}" value="{escape(label)}" style="{EDGE}" edge="1" parent="1" '
        f'source="{lifelines[src]}" target="{lifelines[dst]}">'
        f'<mxGeometry relative="1" as="geometry"><mxPoint y="{y}" as="offset"/></mxGeometry></mxCell>')
save("Приложение_Ж_Диаграмма_взаимодействия.drawio", [p])

# ---------------- З ----------------
p = Page("База данных")
tables = [
    ("suppliers", "id PK<br>name<br>unp<br>region<br>base_price_per_kg", 40, 40),
    ("raw_batches", "id PK<br>batch_no<br>supplier_id FK<br>arrival_datetime<br>physical_weight_kg", 320, 40),
    ("quality_indicators", "id PK<br>batch_id FK<br>fat_percent<br>protein_percent<br>grade", 600, 40),
    ("acceptances", "id PK<br>batch_id FK<br>credited_weight_kg<br>total_amount", 880, 40),
    ("settlements", "id PK<br>supplier_id FK<br>period<br>paid_amount", 40, 300),
    ("receipts", "id PK<br>batch_id FK<br>number<br>amount", 320, 300),
    ("product_batches", "id PK<br>batch_number<br>product_name", 600, 300),
    ("users", "id PK<br>login<br>role<br>totp_enabled", 880, 300),
]
ids = {}
for title, fields, x, y in tables:
    ids[title] = p.box(f"<b>{title}</b><br><br>{fields}", x, y, 210, 140, HEAD if title == "raw_batches" else BOX)
for src, dst, label in [("suppliers", "raw_batches", "1 — N"), ("raw_batches", "quality_indicators", "1 — 1"),
                        ("raw_batches", "acceptances", "1 — N"), ("suppliers", "settlements", "1 — N"),
                        ("raw_batches", "receipts", "1 — N"), ("raw_batches", "product_batches", "N — N")]:
    p.edge(ids[src], ids[dst], label)
save("Приложение_З_Схема_базы_данных.drawio", [p])

(OUT / "README.txt").write_text(
    "Редактируемые схемы приложений в формате draw.io.\n"
    "Откройте файл на https://app.diagrams.net или в программе draw.io.\n"
    "Файлы соответствуют рисункам в приложениях Б, Г, Д, Е, Ж, З.\n", encoding="utf-8")
print("готово:", OUT)
