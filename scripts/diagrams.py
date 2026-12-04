"""Схемы для приложений: рисуются через Pillow, вставляются в Word как PNG."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(r"C:\moloko\Документация\Приложения\images")
OUT.mkdir(parents=True, exist_ok=True)

FONT_DIR = Path(r"C:\Windows\Fonts")
REG = str(FONT_DIR / "times.ttf")
BOLD = str(FONT_DIR / "timesbd.ttf")


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(BOLD if bold else REG, size)


def canvas(width=1700, height=1100):
    image = Image.new("RGB", (width, height), "white")
    return image, ImageDraw.Draw(image)


def box(draw, x, y, w, h, title, lines=None, bold_title=True, size=22):
    draw.rectangle([x, y, x + w, y + h], outline="black", width=3, fill="#F7F7F7")
    title_font = _font(size, bold_title)
    draw.multiline_text((x + 10, y + 10), title, font=title_font, fill="black", spacing=6)
    if lines:
        font = _font(size - 4)
        draw.multiline_text((x + 10, y + 14 + title.count("\n") * (size + 8) + size),
                            "\n".join(lines), font=font, fill="#222222", spacing=5)


def arrow(draw, x1, y1, x2, y2, width=3):
    draw.line([x1, y1, x2, y2], fill="black", width=width)
    import math

    angle = math.atan2(y2 - y1, x2 - x1)
    size = 14
    for offset in (0.5, -0.5):
        px = x2 - size * math.cos(angle - offset)
        py = y2 - size * math.sin(angle - offset)
        draw.line([x2, y2, px, py], fill="black", width=width)


def label(draw, x, y, text, size=18, bold=False, anchor="la"):
    draw.text((x, y), text, font=_font(size, bold), fill="black", anchor=anchor)


def save(image, name):
    path = OUT / name
    image.save(path, "PNG")
    print("схема:", path.name)


# ---------- IDEF0: контекстная диаграмма ----------
def idef0_context():
    image, draw = canvas(1700, 1000)
    box(draw, 600, 380, 520, 240, "A0\nУчёт поставок\nмолока-сырья", size=26)
    label(draw, 20, 300, "ВХОД", 20, True)
    label(draw, 20, 340, "молоко-сырьё, ТТН,\nвесовые показания", 18)
    arrow(draw, 330, 470, 600, 470)
    label(draw, 20, 90, "УПРАВЛЕНИЕ", 20, True)
    label(draw, 20, 130, "СТБ 1598-2006, договоры,\nнормативы, приказы", 18)
    arrow(draw, 850, 300, 850, 380)
    label(draw, 1380, 300, "ВЫХОД", 20, True, anchor="ra")
    label(draw, 1380, 340, "принятая партия, акт,\nквитанция, данные в 1С", 18, anchor="ra")
    arrow(draw, 1120, 470, 1390, 470)
    label(draw, 20, 800, "МЕХАНИЗМ", 20, True)
    label(draw, 20, 840, "приёмщик, лаборант, экономист,\nинформационная система", 18)
    arrow(draw, 850, 620, 850, 700)
    save(image, "idef0_context.png")


# ---------- IDEF0: декомпозиция ----------
def idef0_decomposition():
    image, draw = canvas(1800, 1150)
    boxes = [
        (60, 180, "A1\nРегистрация\nприбытия", ["вес, машина,\nпоставщик"]),
        (500, 180, "A2\nЛабораторный\nконтроль", ["жир, белок,\nсортность"]),
        (940, 180, "A3\nРасчёт\nи документы", ["зачётный вес,\nакт, квитанция"]),
        (1380, 180, "A4\nПередача\nв 1С/склад", ["обмен, журнал,\nидемпотентность"]),
    ]
    for x, y, title, lines in boxes:
        box(draw, x, y, 340, 220, title, lines, size=22)
    for x in (400, 840, 1280):
        arrow(draw, x, 290, x + 100, 290)
    label(draw, 100, 80, "ТТН, машина", 18)
    arrow(draw, 150, 110, 150, 180)
    label(draw, 900, 80, "СТБ 1598-2006, нормы", 18)
    arrow(draw, 950, 110, 950, 180)
    label(draw, 1550, 460, "акт, квитанция,", 18, anchor="ra")
    label(draw, 1550, 490, "GUID 1С", 18, anchor="ra")
    arrow(draw, 1720, 400, 1720, 430)
    save(image, "idef0_decomposition.png")


# ---------- Классы ----------
def class_diagram():
    image, draw = canvas(1800, 1200)
    items = [
        (40, 40, "Supplier", ["id", "name", "unp", "region", "base_fat", "base_price"]),
        (40, 430, "RawBatch", ["id", "batch_no", "supplier_id", "physical_weight_kg", "grade", "status"]),
        (40, 830, "QualityIndicator", ["id", "batch_id", "fat_percent", "protein_percent", "acidity"]),
        (620, 40, "Acceptance", ["id", "batch_id", "total_amount", "is_confirmed", "external_id"]),
        (620, 430, "Receipt", ["id", "number", "batch_id", "amount"]),
        (620, 760, "Settlement", ["id", "supplier_id", "period", "paid_amount"]),
        (1220, 40, "DiscrepancyAct", ["id", "batch_id", "kind", "penalty_amount", "status"]),
        (1220, 380, "ProductBatch", ["id", "product_name", "batch_number", "quantity_kg"]),
        (1220, 720, "IntegrationLog", ["id", "system", "operation", "status"]),
        (1220, 980, "User", ["id", "login", "role", "totp_enabled"]),
    ]
    for x, y, name, fields in items:
        box(draw, x, y, 380, 280, name, fields, size=24)
    arrow(draw, 230, 320, 230, 430)
    arrow(draw, 230, 710, 230, 830)
    arrow(draw, 420, 560, 620, 180)
    arrow(draw, 420, 900, 620, 560)
    arrow(draw, 620, 570, 420, 570)
    arrow(draw, 1000, 560, 1220, 470)
    save(image, "class_diagram.png")


# ---------- Прецеденты ----------
def use_case():
    image, draw = canvas(1800, 1100)
    label(draw, 40, 40, "Приёмщик", 22, True)
    label(draw, 40, 500, "Лаборант", 22, True)
    label(draw, 40, 900, "Экономист / бухгалтер", 22, True)
    label(draw, 1600, 40, "Администратор", 22, True, anchor="ra")
    cases = [
        (520, 60, "Зарегистрировать партию"),
        (520, 190, "Ввести показатели качества"),
        (520, 320, "Определить сорт"),
        (520, 450, "Рассчитать акт и квитанцию"),
        (520, 580, "Оформить расхождение"),
        (520, 710, "Вести взаиморасчёты"),
        (520, 840, "Проследить партию"),
        (520, 960, "Сформировать отчёт"),
    ]
    for x, y, text in cases:
        draw.ellipse([x, y, x + 640, y + 100], outline="black", width=3, fill="#F7F7F7")
        label(draw, x + 320, y + 50, text, 20, anchor="mm")
    for y in (110, 240, 370, 500):
        arrow(draw, 200, y + 40, 520, y + 40)
    arrow(draw, 240, 560, 520, 760)
    arrow(draw, 240, 600, 520, 500)
    arrow(draw, 240, 960, 520, 1010)
    arrow(draw, 1580, 110, 1160, 110)
    save(image, "use_case.png")


# ---------- Последовательность ----------
def sequence():
    image, draw = canvas(1800, 1050)
    actors = ["Приёмщик", "Система", "База данных", "Лаборант", "1С"]
    xs = [150, 520, 900, 1250, 1620]
    for x, name in zip(xs, actors):
        draw.rectangle([x - 110, 40, x + 110, 110], outline="black", width=3, fill="#F2F2F2")
        label(draw, x, 75, name, 20, True, anchor="mm")
        draw.line([x, 110, x, 1000], fill="black", width=2)

    steps = [
        (150, 520, 200, "1. Создать партию"),
        (520, 900, 280, "2. INSERT raw_batches"),
        (520, 150, 360, "3. Статус «на контроле»"),
        (1250, 520, 430, "4. Ввести качество"),
        (520, 900, 490, "5. INSERT quality_indicators"),
        (520, 1250, 560, "6. Сорт и зачётный вес"),
        (1250, 520, 630, "7. Подтвердить акт"),
        (520, 900, 690, "8. INSERT acceptances"),
        (520, 1620, 760, "9. Передать партию в 1С"),
        (520, 150, 830, "10. Журнал: success, GUID"),
    ]
    for x1, x2, y, text in steps:
        arrow(draw, x1, y, x2, y)
        label(draw, (x1 + x2) // 2, y - 32, text, 17, anchor="mm")
    save(image, "sequence.png")


# ---------- Схема БД ----------
def db_schema():
    image, draw = canvas(1800, 1200)
    tables = [
        (40, 40, "suppliers", ["PK id", "name", "unp", "region", "base_price_per_kg"]),
        (40, 360, "raw_batches", ["PK id", "FK supplier_id", "batch_no", "arrival_datetime", "status"]),
        (40, 700, "quality_indicators", ["PK id", "FK batch_id", "fat_percent", "protein_percent"]),
        (620, 40, "acceptances", ["PK id", "FK batch_id", "FK supplier_id", "total_amount", "is_confirmed"]),
        (620, 380, "receipts", ["PK id", "FK batch_id", "number", "amount"]),
        (620, 680, "settlements", ["PK id", "FK supplier_id", "period", "paid_amount"]),
        (620, 960, "discrepancy_acts", ["PK id", "FK batch_id", "kind", "penalty_amount"]),
        (1200, 40, "users", ["PK id", "login", "role", "is_active"]),
        (1200, 320, "shift", ["PK id", "opened_at", "closed_at", "is_open"]),
        (1200, 600, "integration_log", ["PK id", "system", "operation", "idempotency_key"]),
        (1200, 900, "product_batches", ["PK id", "product_name", "batch_number"]),
    ]
    boxes = {}
    for x, y, name, fields in tables:
        box(draw, x, y, 360, 260, name, fields, size=22)
        boxes[name] = (x, y)
    arrow(draw, 220, 300, 220, 360)
    arrow(draw, 220, 620, 220, 700)
    arrow(draw, 400, 480, 620, 160)
    arrow(draw, 400, 500, 620, 480)
    arrow(draw, 400, 480, 620, 780)
    arrow(draw, 400, 830, 620, 1060)
    save(image, "db_schema.png")


# ---------- Структура организации ----------
def org_chart():
    image, draw = canvas(1800, 900)
    box(draw, 620, 40, 560, 110, "Директор филиала", size=24)
    box(draw, 120, 260, 400, 120, "Начальник\nпроизводства", size=22)
    box(draw, 600, 260, 300, 120, "Главный\nбухгалтер", size=22)
    box(draw, 980, 260, 320, 120, "Главный\nтехнолог", size=22)
    box(draw, 1380, 260, 380, 120, "Инженер-\nпрограммист", size=22)
    box(draw, 40, 520, 340, 120, "Участок приёмки\n(приёмщики)", size=20)
    box(draw, 420, 520, 340, 120, "Лаборатория\n(лаборанты)", size=20)
    box(draw, 1200, 520, 340, 120, "Склад\nсырья", size=20)
    for x in (320, 750, 1140, 1570):
        draw.line([900, 150, 900, 200], fill="black", width=3)
        draw.line([x, 200, x, 260], fill="black", width=3)
    draw.line([320, 200, 1570, 200], fill="black", width=3)
    arrow(draw, 210, 380, 210, 520)
    arrow(draw, 590, 380, 590, 520)
    arrow(draw, 1560, 380, 1360, 520)
    save(image, "org_chart.png")


def build_all() -> None:
    idef0_context()
    idef0_decomposition()
    class_diagram()
    use_case()
    sequence()
    db_schema()
    org_chart()


if __name__ == "__main__":
    build_all()
