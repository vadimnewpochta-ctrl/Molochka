# -*- coding: utf-8 -*-
"""Рисует диаграммы приложений (Pillow): структура, IDEF0, классы, прецеденты, последовательность, ER."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(r"C:\moloko\Документация\Приложения_Жабинский\images")
OUT.mkdir(parents=True, exist_ok=True)

SCALE = 2
W, H = 2000, 1300
BG = (255, 255, 255)
BOX = (234, 243, 238)
ACCENT = (15, 90, 70)
BORDER = (47, 79, 67)
TEXT = (31, 41, 55)
MUTED = (90, 105, 120)
ARROW = (55, 65, 81)

FONT = "C:/Windows/Fonts/arial.ttf"
FONT_B = "C:/Windows/Fonts/arialbd.ttf"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_B if bold else FONT, size * SCALE)


def wrap(draw, text: str, fnt, max_width: int) -> list[str]:
    words = text.split()
    lines, current = [], ""
    for word in words:
        probe = (current + " " + word).strip()
        if draw.textlength(probe, font=fnt) <= max_width or not current:
            current = probe
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def box(draw, x, y, w, h, text, size=26, bold=False, fill=BOX, border=BORDER, radius=14):
    draw.rounded_rectangle([x, y, x + w, y + h], radius=radius, fill=fill, outline=border, width=3 * SCALE)
    fnt = font(size, bold)
    lines = []
    for part in text.split("\n"):
        lines.extend(wrap(draw, part, fnt, w - 24 * SCALE))
    total = len(lines) * (size + 8) * SCALE
    cy = y + h / 2 - total / 2
    for line in lines:
        width = draw.textlength(line, font=fnt)
        draw.text((x + w / 2 - width / 2, cy), line, font=fnt, fill=TEXT)
        cy += (size + 8) * SCALE


def arrow(draw, points, label=None, size=20, dashed=False):
    for i in range(len(points) - 1):
        (x1, y1), (x2, y2) = points[i], points[i + 1]
        if dashed:
            # пунктир
            length = max(abs(x2 - x1), abs(y2 - y1))
            steps = max(1, int(length / (18 * SCALE)))
            for s in range(steps):
                t1, t2 = s / steps, min(1, (s + 0.5) / steps)
                draw.line([x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1,
                           x1 + (x2 - x1) * t2, y1 + (y2 - y1) * t2], fill=ARROW, width=3 * SCALE)
        else:
            draw.line([x1, y1, x2, y2], fill=ARROW, width=3 * SCALE)
    (x1, y1), (x2, y2) = points[-2], points[-1]
    import math
    angle = math.atan2(y2 - y1, x2 - x1)
    head = 14 * SCALE
    draw.polygon([
        (x2, y2),
        (x2 - head * math.cos(angle - 0.4), y2 - head * math.sin(angle - 0.4)),
        (x2 - head * math.cos(angle + 0.4), y2 - head * math.sin(angle + 0.4)),
    ], fill=ARROW)
    if label:
        fnt = font(size)
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        width = draw.textlength(label, font=fnt)
        draw.text((mx - width / 2, my - (size + 6) * SCALE), label, font=fnt, fill=MUTED)


def caption(draw, text, y=None):
    fnt = font(24, True)
    width = draw.textlength(text, font=fnt)
    draw.text((W / 2 - width / 2, y or H - 70), text, font=fnt, fill=TEXT)


def canvas(title: str):
    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)
    draw.text((30 * SCALE, 20 * SCALE), title, font=font(30, True), fill=ACCENT)
    return image, draw


def save(image, name):
    path = OUT / name
    image.save(path, "PNG")
    print(name, image.size, f"{path.stat().st_size / 1024:.0f} КБ")


# ---------------- Б. Организационная структура ----------------
def org_chart():
    image, d = canvas("Организационная структура филиала")
    box(d, 700, 90, 600, 110, "Директор филиала", 28, True, fill=(214, 232, 222))
    nodes = [
        (110, 300, "Отдел приёмки\nсырья"),
        (560, 300, "Лаборатория\nкачества"),
        (1010, 300, "Планово-экономический\nотдел"),
        (1460, 300, "Бухгалтерия"),
    ]
    for x, y, text in nodes:
        box(d, x, y, 430, 120, text, 24, True)
    cx = 1000
    d.line([cx, 200, cx, 250], fill=ARROW, width=3 * SCALE)
    d.line([325, 250, 1675, 250], fill=ARROW, width=3 * SCALE)
    for x, _, _ in nodes:
        d.line([x + 215, 250, x + 215, 300], fill=ARROW, width=3 * SCALE)
    subs = [
        (110, 540, "Приёмщики,\nвесовщики"),
        (560, 540, "Лаборанты"),
        (1010, 540, "Экономисты,\nнормировщики"),
        (1460, 540, "Бухгалтеры,\nкассиры"),
    ]
    for x, y, text in subs:
        box(d, x + 60, y, 310, 110, text, 21, fill=(245, 249, 246))
    for x, _, _ in nodes:
        d.line([x + 215, 420, x + 215, 540], fill=ARROW, width=3 * SCALE)
        arrow(d, [(x + 215, 520), (x + 215, 540)])
    caption(d, "Рисунок Б.1 — Организационная структура филиала")
    save(image, "org_structure.png")


# ---------------- Г. IDEF0 ----------------
def idef0_context():
    image, d = canvas("Контекстная диаграмма IDEF0 (A-0)")
    box(d, 620, 450, 760, 280, "A0\nУчёт поставок\nсырья", 34, True, fill=(214, 232, 222))
    arrow(d, [(120, 540), (620, 540)], "ТТН, молоко-сырьё")
    arrow(d, [(120, 650), (620, 650)], "Данные лаборатории")
    arrow(d, [(700, 120), (700, 450)], "СТБ 1598-2006")
    arrow(d, [(900, 120), (900, 450)], "Договоры, цены")
    arrow(d, [(1100, 120), (1100, 450)], "Регламент приёмки")
    arrow(d, [(800, 850), (800, 730)], "Персонал")
    arrow(d, [(980, 850), (980, 730)], "ИС, оборудование")
    arrow(d, [(1380, 540), (1850, 540)], "Акты, квитанции")
    arrow(d, [(1380, 650), (1850, 650)], "Отчёты, платежи")
    caption(d, "Рисунок Г.1 — Контекстная диаграмма A-0")
    save(image, "idef0_context.png")


def idef0_decomp():
    image, d = canvas("Декомпозиция процесса учёта поставок")
    blocks = [
        (80, 160, 560, 150, "A1\nПринять партию\n(ТТН, вес)"),
        (720, 160, 560, 150, "A2\nЛабораторный\nанализ"),
        (1360, 160, 560, 150, "A3\nОпределить\nсортность"),
        (80, 480, 560, 150, "A4\nРассчитать зачётный\nвес и стоимость"),
        (720, 480, 560, 150, "A5\nОформить акт\nи квитанцию"),
        (1360, 480, 560, 150, "A6\nВзаиморасчёты\nс поставщиком"),
        (720, 800, 560, 150, "A7\nОтчётность\nи передача в 1С"),
    ]
    for x, y, w, h, text in blocks:
        box(d, x, y, w, h, text, 24, True)
    arrow(d, [(640, 235), (720, 235)])
    arrow(d, [(1280, 235), (1360, 235)])
    arrow(d, [(1640, 310), (1640, 390), (920, 390), (920, 480)])
    arrow(d, [(640, 555), (720, 555)])
    arrow(d, [(1280, 555), (1360, 555)])
    arrow(d, [(1640, 630), (1640, 730), (1280, 730), (1280, 800)])
    arrow(d, [(360, 310), (360, 480)])
    arrow(d, [(1000, 630), (1000, 800)])
    caption(d, "Рисунок Г.2 — Декомпозиция процесса")
    save(image, "idef0_decomp.png")


# ---------------- Д. Классы ----------------
def class_diagram():
    image, d = canvas("Диаграмма классов")
    classes = [
        (60, 120, 430, "Поставщик", ["id", "наименование", "УНП", "район", "цена"]),
        (560, 120, 430, "Партия сырья", ["id", "номер", "дата", "вес", "статус"]),
        (1060, 120, 430, "Показатели качества", ["жир, %", "белок, %", "кислотность", "сорт"]),
        (1560, 120, 400, "Акт приёмки", ["номер", "зачётный вес", "сумма"]),
        (60, 480, 430, "Квитанция", ["номер", "дата", "сумма"]),
        (560, 480, 430, "Платёж", ["дата", "сумма", "назначение"]),
        (1060, 480, 430, "Пользователь", ["логин", "роль", "2FA"]),
        (1560, 480, 400, "Партия продукции", ["номер", "вид", "дата"]),
    ]
    for x, y, w, title, fields in classes:
        h = 90 + len(fields) * 40
        d.rounded_rectangle([x, y, x + w, y + h], radius=12, fill=BOX, outline=BORDER, width=3 * SCALE)
        d.rectangle([x, y, x + w, y + 56], fill=(214, 232, 222), outline=BORDER, width=3 * SCALE)
        fnt = font(22, True)
        tw = d.textlength(title, font=fnt)
        d.text((x + w / 2 - tw / 2, y + 12), title, font=fnt, fill=TEXT)
        fnt2 = font(19)
        for i, field in enumerate(fields):
            d.text((x + 18, y + 70 + i * 40), "• " + field, font=fnt2, fill=TEXT)
    # связи
    arrow(d, [(490, 200), (560, 200)], "1 — N")
    arrow(d, [(990, 200), (1060, 200)], "1 — 1")
    arrow(d, [(1490, 200), (1560, 200)], "1 — N")
    arrow(d, [(1560, 300), (1560, 400), (275, 400), (275, 480)], "N — 1", dashed=True)
    arrow(d, [(1490, 300), (1490, 380), (775, 380), (775, 480)], "1 — N")
    arrow(d, [(990, 300), (990, 480)], "1 — N")
    arrow(d, [(275, 700), (275, 780)], "")
    caption(d, "Рисунок Д.1 — Диаграмма классов предметной области")
    save(image, "class_diagram.png")


# ---------------- Е. Прецеденты ----------------
def use_case():
    image, d = canvas("Диаграмма прецедентов")
    d.rounded_rectangle([520, 110, 1500, 1120], radius=18, fill=(250, 252, 251), outline=BORDER, width=3 * SCALE)
    d.text((960, 120), "Система учёта поставок сырья", font=font(24, True), fill=ACCENT)
    uses = [
        (600, 200, 360, 80, "Войти в систему / 2FA"),
        (600, 330, 360, 80, "Принять партию"),
        (600, 460, 360, 80, "Ввести показатели качества"),
        (600, 590, 360, 80, "Определить сортность"),
        (600, 720, 360, 80, "Оформить акт и квитанцию"),
        (1000, 330, 360, 80, "Провести платёж"),
        (1000, 460, 360, 80, "Построить отчёт"),
        (1000, 590, 360, 80, "Вести взаиморасчёты"),
        (1000, 720, 360, 80, "Управлять пользователями"),
    ]
    for x, y, w, h, text in uses:
        d.ellipse([x, y, x + w, y + h], fill=BOX, outline=BORDER, width=3 * SCALE)
        fnt = font(20)
        lines = wrap(d, text, fnt, w - 40 * SCALE)
        cy = y + h / 2 - len(lines) * 20 * SCALE / 2
        for line in lines:
            tw = d.textlength(line, font=fnt)
            d.text((x + w / 2 - tw / 2, cy), line, font=fnt, fill=TEXT)
            cy += 24 * SCALE
    actors = [
        (60, 260, "Приёмщик"),
        (60, 520, "Лаборант"),
        (1720, 260, "Экономист"),
        (1720, 520, "Бухгалтер"),
        (1720, 780, "Руководитель"),
        (60, 820, "Администратор"),
    ]
    for x, y, name in actors:
        d.ellipse([x + 70, y, x + 130, y + 60], outline=BORDER, width=3 * SCALE)
        d.line([x + 100, y + 60, x + 100, y + 130], fill=BORDER, width=3 * SCALE)
        d.line([x + 60, y + 90, x + 140, y + 90], fill=BORDER, width=3 * SCALE)
        d.line([x + 100, y + 130, x + 65, y + 175], fill=BORDER, width=3 * SCALE)
        d.line([x + 100, y + 130, x + 135, y + 175], fill=BORDER, width=3 * SCALE)
        fnt = font(21, True)
        tw = d.textlength(name, font=fnt)
        d.text((x + 100 - tw / 2, y + 185), name, font=fnt, fill=TEXT)
    # связи
    for x1, y1, x2, y2 in [
        (200, 330, 600, 250), (200, 560, 600, 370), (200, 560, 600, 500),
        (1780, 330, 1360, 370), (1780, 560, 1360, 250), (1780, 560, 1360, 370),
        (1780, 850, 1360, 500), (200, 900, 1000, 760),
    ]:
        d.line([x1, y1, x2, y2], fill=ARROW, width=2 * SCALE)
    caption(d, "Рисунок Е.1 — Диаграмма прецедентов")
    save(image, "use_case.png")


# ---------------- Ж. Последовательность ----------------
def sequence():
    image, d = canvas("Диаграмма последовательности: приёмка партии")
    actors = ["Приёмщик", "Система", "Лаборатория", "Экономист", "Бухгалтерия"]
    xs = [180, 620, 1060, 1450, 1820]
    for x, name in zip(xs, actors):
        box(d, x - 130, 110, 260, 80, name, 22, True)
        d.line([x, 190, x, 1120], fill=(150, 160, 170), width=2 * SCALE)
    messages = [
        (0, 1, 260, "Создать партию (ТТН, вес)"),
        (1, 1, 330, "Сохранить, рассчитать зачётный вес"),
        (1, 2, 430, "Передать партию в лабораторию"),
        (2, 1, 520, "Внести жир, белок, кислотность"),
        (1, 1, 590, "Определить сорт по СТБ 1598-2006"),
        (1, 3, 690, "Передать акт на проверку"),
        (3, 1, 770, "Подтвердить акт приёмки"),
        (1, 4, 870, "Сформировать квитанцию"),
        (4, 1, 960, "Зарегистрировать платёж"),
        (1, 1, 1050, "Записать аудит, отправить уведомления"),
    ]
    for s, t, y, text in messages:
        x1, x2 = xs[s], xs[t]
        if x1 == x2:
            d.arc([x1 - 40, y - 40, x1 + 40, y + 40], 270, 90, fill=ARROW, width=2 * SCALE)
        else:
            arrow(d, [(x1, y), (x2, y)])
        fnt = font(18)
        tw = d.textlength(text, font=fnt)
        d.text((min(x1, x2) + abs(x2 - x1) / 2 - tw / 2, y - 32 * SCALE), text, font=fnt, fill=TEXT)
    caption(d, "Рисунок Ж.1 — Диаграмма последовательности приёмки")
    save(image, "sequence.png")


# ---------------- З. ER ----------------
def er_diagram():
    image, d = canvas("Схема базы данных (основные таблицы)")
    tables = [
        (50, 110, 420, "suppliers", ["id PK", "name", "unp", "region", "base_price_per_kg"]),
        (530, 110, 430, "raw_batches", ["id PK", "batch_no", "supplier_id FK", "arrival_datetime", "physical_weight_kg"]),
        (1030, 110, 430, "quality_indicators", ["id PK", "batch_id FK", "fat_percent", "protein_percent", "grade"]),
        (1530, 110, 420, "acceptances", ["id PK", "batch_id FK", "settlement_weight_kg", "amount"]),
        (50, 560, 420, "settlements", ["id PK", "supplier_id FK", "period", "paid_amount"]),
        (530, 560, 430, "receipts", ["id PK", "batch_id FK", "number", "amount"]),
        (1030, 560, 430, "product_batches", ["id PK", "product_name", "produced_at"]),
        (1530, 560, 420, "users", ["id PK", "login", "role", "totp_enabled"]),
    ]
    for x, y, w, title, fields in tables:
        h = 76 + len(fields) * 38
        d.rounded_rectangle([x, y, x + w, y + h], radius=10, fill=BOX, outline=BORDER, width=3 * SCALE)
        d.rectangle([x, y, x + w, y + 50], fill=(214, 232, 222), outline=BORDER, width=3 * SCALE)
        fnt = font(21, True)
        d.text((x + 14, y + 12), title, font=fnt, fill=TEXT)
        fnt2 = font(18)
        for i, field in enumerate(fields):
            d.text((x + 16, y + 62 + i * 38), field, font=fnt2, fill=TEXT)
    arrow(d, [(470, 180), (530, 180)], "1 — N")
    arrow(d, [(960, 180), (1030, 180)], "1 — 1")
    arrow(d, [(960, 240), (1000, 240), (1000, 110), (1530, 110)], "1 — N", dashed=True)
    arrow(d, [(260, 330), (260, 560)], "1 — N")
    arrow(d, [(960, 330), (960, 420), (750, 420), (750, 560)], "1 — N")
    arrow(d, [(1460, 330), (1460, 420), (1245, 420), (1245, 560)], "N — N")
    caption(d, "Рисунок З.1 — Схема базы данных")
    save(image, "er_diagram.png")


if __name__ == "__main__":
    org_chart()
    idef0_context()
    idef0_decomp()
    class_diagram()
    use_case()
    sequence()
    er_diagram()
    print("готово:", OUT)
