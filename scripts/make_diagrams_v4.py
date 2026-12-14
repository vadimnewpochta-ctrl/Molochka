# -*- coding: utf-8 -*-
"""Новые схемы в строгом чёрно-белом стиле: оргструктура, IDEF0 (2 листа), классы,
прецеденты, последовательность, ER (3 листа). Без подписей внутри картинок."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(r"C:\moloko\Документация\Приложения_Жабинский\images")
OUT.mkdir(parents=True, exist_ok=True)

W, H = 2200, 1400
WHITE = (255, 255, 255)
BLACK = (20, 20, 20)
GRAY = (238, 238, 238)
LGRAY = (210, 210, 210)
FONT = "C:/Windows/Fonts/arial.ttf"
FONT_B = "C:/Windows/Fonts/arialbd.ttf"


def F(size, bold=False):
    return ImageFont.truetype(FONT_B if bold else FONT, size)


def canvas(title=None):
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    if title:
        d.text((40, 24), title, font=F(30, True), fill=BLACK)
    return img, d


def wrap(d, text, font, max_w):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        probe = (cur + " " + w).strip()
        if d.textlength(probe, font=font) <= max_w or not cur:
            cur = probe
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def box(d, x, y, w, h, text, size=26, bold=False, header=None, radius=0, align="center"):
    d.rounded_rectangle([x, y, x + w, y + h], radius=radius, fill=WHITE, outline=BLACK, width=3)
    top = y
    if header:
        d.rectangle([x + 2, y + 2, x + w - 2, y + 50], fill=GRAY, outline=BLACK, width=2)
        d.text((x + 14, y + 12), header, font=F(min(size, 26), True), fill=BLACK)
        top = y + 54
    font = F(size, bold)
    lines = []
    for part in text.split("\n"):
        lines.extend(wrap(d, part, font, w - 24))
    lh = size + 8
    total = len(lines) * lh
    cy = top + (y + h - top) / 2 - total / 2
    for line in lines:
        tw = d.textlength(line, font=font)
        tx = x + (w - tw) / 2 if align == "center" else x + 14
        d.text((tx, cy), line, font=font, fill=BLACK)
        cy += lh


def arrow(d, pts, width=3, dashed=False, label=None, label_pos=None, size=22, head=True):
    for i in range(len(pts) - 1):
        (x1, y1), (x2, y2) = pts[i], pts[i + 1]
        if dashed:
            length = math.hypot(x2 - x1, y2 - y1)
            steps = max(1, int(length / 16))
            for s in range(steps):
                t1, t2 = s / steps, min(1, (s + 0.5) / steps)
                d.line([x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1,
                        x1 + (x2 - x1) * t2, y1 + (y2 - y1) * t2], fill=BLACK, width=width)
        else:
            d.line([x1, y1, x2, y2], fill=BLACK, width=width)
    if head:
        (x1, y1), (x2, y2) = pts[-2], pts[-1]
        ang = math.atan2(y2 - y1, x2 - x1)
        hs = 13
        d.polygon([(x2, y2),
                   (x2 - hs * math.cos(ang - 0.42), y2 - hs * math.sin(ang - 0.42)),
                   (x2 - hs * math.cos(ang + 0.42), y2 - hs * math.sin(ang + 0.42))], fill=BLACK)
    if label:
        font = F(size)
        tw = d.textlength(label, font=font)
        if label_pos:
            lx, ly = label_pos
        else:
            mx = (pts[0][0] + pts[-1][0]) / 2
            my = (pts[0][1] + pts[-1][1]) / 2
            lx, ly = mx - tw / 2, my - size - 6
        d.rectangle([lx - 4, ly - 2, lx + tw + 4, ly + size + 4], fill=WHITE)
        d.text((lx, ly), label, font=font, fill=BLACK)


def save(img, name):
    img.save(OUT / name)
    print(name, img.size)


# ================= 1. Оргструктура =================
img, d = canvas()
box(d, 780, 70, 640, 100, "Директор филиала", 30, True, radius=8)
depts = [(60, "Отдел приёмки\nсырья"), (560, "Лаборатория\nкачества"),
         (1060, "Планово-экономический\nотдел"), (1560, "Бухгалтерия")]
d.line([1100, 170, 1100, 215], fill=BLACK, width=3)
d.line([280, 215, 1800, 215], fill=BLACK, width=3)
for x, label in depts:
    d.line([x + 240, 215, x + 240, 270], fill=BLACK, width=3)
    box(d, x, 270, 480, 110, label, 26, True, radius=8)
subs = [(110, "Приёмщики,\nвесовщики"), (610, "Лаборанты"),
        (1110, "Экономисты,\nнормировщики"), (1610, "Бухгалтеры,\nкассиры")]
for i, (x, label) in enumerate(subs):
    dx = depts[i][0] + 240
    d.line([dx, 380, dx, 440], fill=BLACK, width=3)
    d.line([dx, 440, x + 190, 440], fill=BLACK, width=3)
    d.line([x + 190, 440, x + 190, 500], fill=BLACK, width=3)
    box(d, x, 500, 380, 90, label, 23, radius=8)
save(img, "org_v4.png")

# ================= 2. IDEF0 контекст =================
img, d = canvas()
bx, by, bw, bh = 760, 480, 660, 300
box(d, bx, by, bw, bh, "A0\nУчёт поставок\nсырья", 40, True)
inputs = [("ТТН и данные машины", 530), ("Молоко-сырьё", 590),
          ("Данные лаборатории", 650), ("Заявка поставщика", 710)]
for label, y in inputs:
    arrow(d, [(130, y), (bx, y)])
    font = F(23)
    d.text((145, y - 31), label, font=font, fill=BLACK)
controls = [("СТБ 1598-2006", 920), ("Договоры и цены", 1110), ("Регламент приёмки", 1280)]
for label, x in controls:
    arrow(d, [(x, 170), (x, by)])
    tw = d.textlength(label, font=F(23))
    d.text((x - tw / 2, 130), label, font=F(23), fill=BLACK)
mechs = [("Приёмщик, лаборант, экономист", 930), ("ИС, весы, лаборатория", 1240)]
for label, x in mechs:
    arrow(d, [(x, 1170), (x, by + bh)])
    tw = d.textlength(label, font=F(23))
    d.text((x - tw / 2, 1180), label, font=F(23), fill=BLACK)
outputs = [("Акт приёмки", 530), ("Квитанция", 590),
           ("Отчёты и аналитика", 650), ("Данные для 1С и склада", 710)]
for label, y in outputs:
    arrow(d, [(bx + bw, y), (2070, y)])
    d.text((bx + bw + 20, y - 31), label, font=F(23), fill=BLACK)
d.text((130, 300), "Входы", font=F(26, True), fill=BLACK)
d.text((930, 80), "Управление", font=F(26, True), fill=BLACK)
d.text((930, 1235), "Механизмы", font=F(26, True), fill=BLACK)
d.text((1900, 300), "Выходы", font=F(26, True), fill=BLACK)
save(img, "idef0_context_v4.png")

# ================= 3. IDEF0 декомпозиция =================
img, d = canvas()
bw, bh = 580, 180
A = {
    "A1": (60, 210, "A1\nПринять партию\n(проверить ТТН, взвесить)"),
    "A2": (760, 210, "A2\nПровести лабораторный\nанализ"),
    "A3": (1460, 210, "A3\nОпределить сортность\nпо СТБ 1598-2006"),
    "A4": (60, 620, "A4\nРассчитать зачётный вес\nи стоимость"),
    "A5": (760, 620, "A5\nОформить акт приёмки\nи квитанцию"),
    "A6": (1460, 620, "A6\nВыполнить\nвзаиморасчёты"),
    "A7": (760, 1010, "A7\nСформировать отчётность\nи передать в 1С"),
}
for key, (x, y, text) in A.items():
    box(d, x, y, bw, bh, text, 25, True, radius=6)
arrow(d, [(60, 300), (10, 300)] if False else [(140, 140), (140, 210)])
arrow(d, [(140, 210), (140, 210)], head=False)
# входы в A1
arrow(d, [(20, 260), (60, 260)])
d.text((20, 220), "ТТН, вес", font=F(20), fill=BLACK)
# управление
for x in (200, 900, 1600):
    arrow(d, [(x, 120), (x, 210)])
d.text((620, 80), "СТБ 1598-2006, договоры, нормы, цены, регламент", font=F(22), fill=BLACK)
# механизмы
arrow(d, [(350, 900), (350, 800)])
arrow(d, [(1050, 1300), (1050, 1190)])
d.text((390, 860), "Приёмщик, ИС", font=F(20), fill=BLACK)
d.text((1090, 1250), "Экономист, бухгалтер, ИС", font=F(20), fill=BLACK)
# связи между блоками
arrow(d, [(640, 280), (760, 280)])
arrow(d, [(1340, 280), (1460, 280)])
arrow(d, [(1750, 390), (1750, 470), (350, 470), (350, 620)])
arrow(d, [(640, 700), (760, 700)])
arrow(d, [(1340, 700), (1460, 700)])
arrow(d, [(1750, 800), (1750, 870), (1050, 870), (1050, 1010)])
# выход вправо из A6
arrow(d, [(2040, 690), (2160, 690)])
d.text((1900, 640), "Отчёты", font=F(20), fill=BLACK)
# подписи
d.text((650, 235), "данные партии", font=F(20), fill=BLACK)
d.text((1350, 235), "показатели", font=F(20), fill=BLACK)
d.text((1850, 450), "сорт, вес", font=F(20), fill=BLACK)
d.text((650, 655), "зачётный вес", font=F(20), fill=BLACK)
d.text((1350, 655), "акт", font=F(20), fill=BLACK)
d.text((2000, 730), "сумма", font=F(20), fill=BLACK)
save(img, "idef0_decomp_v4.png")

# ================= 4. Диаграмма классов =================
img, d = canvas()
classes = [
    (60, 120, "Поставщик", ["id : bigint", "name : varchar", "unp : varchar", "region : varchar",
                             "base_price_per_kg : numeric"], ["getPrice() : Decimal"]),
    (600, 120, "Партия сырья", ["id : bigint", "batch_no : varchar", "supplier_id : bigint",
                                "physical_weight_kg : numeric", "grade : varchar", "status : varchar"],
     ["calcCreditedWeight()", "getGrade()"]),
    (1140, 120, "Показатели качества", ["id : bigint", "batch_id : bigint", "name : varchar",
                                       "value : numeric", "unit : varchar"], ["getGrade()"]),
    (1680, 120, "Акт приёмки", ["id : bigint", "doc_number : varchar", "batch_id : bigint",
                               "total_amount : numeric", "is_confirmed : bool"], ["confirm()"]),
    (60, 700, "Квитанция", ["id : bigint", "number : varchar", "batch_id : bigint",
                            "amount : numeric"], ["printPDF()"]),
    (600, 700, "Платёж", ["id : bigint", "supplier_id : bigint", "period : varchar",
                          "paid_amount : numeric", "debt_amount : numeric"], []),
    (1140, 700, "Пользователь", ["id : bigint", "login : varchar", "role : varchar",
                                 "is_active : bool", "totp_enabled : bool"], ["hasPermission() : bool"]),
    (1680, 700, "Партия продукции", ["id : bigint", "batch_number : varchar",
                                     "product_name : varchar", "quantity_kg : numeric"], []),
]


def uml_box(x, y, w, title, attrs, methods):
    ah = 60
    rh = 30
    h = ah + rh * len(attrs) + 14 + (rh * len(methods) if methods else 0)
    d.rectangle([x, y, x + w, y + h], fill=WHITE, outline=BLACK, width=3)
    d.rectangle([x, y, x + w, y + ah], fill=GRAY, outline=BLACK, width=3)
    tw = d.textlength(title, font=F(22, True))
    d.text((x + w / 2 - tw / 2, y + 16), title, font=F(22, True), fill=BLACK)
    yy = y + ah + 6
    for a in attrs:
        d.text((x + 12, yy), a, font=F(19), fill=BLACK)
        yy += rh
    if methods:
        d.line([x, yy + 2, x + w, yy + 2], fill=BLACK, width=2)
        yy += 8
        for m in methods:
            d.text((x + 12, yy), m, font=F(19), fill=BLACK)
            yy += rh
    return (x, y, x + w, y + h)


boxes = {}
for x, y, title, attrs, methods in classes:
    boxes[title] = uml_box(x, y, 480, title, attrs, methods)


def assoc(a, b, label_a, label_b, route=None):
    pts = route or [((boxes[a][0] + boxes[a][2]) / 2, boxes[a][3]), ((boxes[b][0] + boxes[b][2]) / 2, boxes[b][1])]
    for i in range(len(pts) - 1):
        d.line([pts[i], pts[i + 1]], fill=BLACK, width=3)
    d.text((pts[0][0] - 12, pts[0][1] + 4), label_a, font=F(20), fill=BLACK)
    d.text((pts[-1][0] - 12, pts[-1][1] - 30), label_b, font=F(20), fill=BLACK)


assoc("Поставщик", "Партия сырья", "1", "0..*", [(540, 250), (600, 250)])
assoc("Партия сырья", "Показатели качества", "1", "0..*", [(1080, 250), (1140, 250)])
assoc("Партия сырья", "Акт приёмки", "1", "0..*", [(1080, 330), (1680, 330)])
assoc("Поставщик", "Платёж", "1", "0..*", [(300, 520), (300, 620), (840, 620), (840, 700)])
assoc("Партия сырья", "Квитанция", "1", "0..*", [(760, 420), (760, 520), (300, 520), (300, 700)])
assoc("Акт приёмки", "Квитанция", "1", "0..*", [(1920, 440), (1920, 580), (300, 580), (300, 700)])
assoc("Пользователь", "Партия сырья", "создаёт", "0..*", [(1380, 520), (1380, 560), (840, 560), (840, 420)])
assoc("Партия сырья", "Партия продукции", "0..*", "0..*", [(1080, 420), (1080, 640), (1920, 640), (1920, 700)])
assoc("Пользователь", "Акт приёмки", "подтверждает", "0..1", [(1620, 480), (1620, 540), (1920, 540), (1920, 420)])
save(img, "class_v4.png")

# ================= 5. Прецеденты =================
img, d = canvas()
d.rectangle([520, 60, 1680, 1320], outline=BLACK, width=3)
tw = d.textlength("Система учёта поставок сырья", font=F(28, True))
d.text((520 + (1160 - tw) / 2, 80), "Система учёта поставок сырья", font=F(28, True), fill=BLACK)
uses = [
    (620, 150, "Войти в систему / 2FA"),
    (620, 300, "Оставить заявку на доступ"),
    (620, 450, "Принять партию"),
    (620, 600, "Ввести показатели качества"),
    (620, 750, "Определить сортность"),
    (1050, 150, "Оформить акт и квитанцию"),
    (1050, 300, "Рассчитать зачётный вес"),
    (1050, 450, "Провести платёж"),
    (1050, 600, "Построить отчёт"),
    (1050, 750, "Управлять пользователями"),
]
uc = {}
for x, y, text in uses:
    d.ellipse([x, y, x + 390, y + 100], outline=BLACK, width=3, fill=WHITE)
    font = F(21)
    lines = wrap(d, text, font, 340)
    cy = y + 50 - len(lines) * 14
    for line in lines:
        lw = d.textlength(line, font=font)
        d.text((x + 195 - lw / 2, cy), line, font=font, fill=BLACK)
        cy += 28
    uc[text] = (x, y)


def actor(x, y, name):
    d.ellipse([x - 24, y - 80, x + 24, y - 32], outline=BLACK, width=3)
    d.line([x, y - 32, x, y + 40], fill=BLACK, width=3)
    d.line([x - 46, y - 5, x + 46, y - 5], fill=BLACK, width=3)
    d.line([x, y + 40, x - 34, y + 90], fill=BLACK, width=3)
    d.line([x, y + 40, x + 34, y + 90], fill=BLACK, width=3)
    tw = d.textlength(name, font=F(23, True))
    d.text((x - tw / 2, y + 100), name, font=F(23, True), fill=BLACK)


def connect_actor(ax, ay, title):
    ux, uy = uc[title]
    tx = ux if ax < ux else ux + 390
    ty = uy + 50
    d.line([ax, ay, tx, ty], fill=BLACK, width=2)

actor(220, 250, "Приёмщик")
actor(220, 520, "Лаборант")
actor(220, 800, "Пользователь")
actor(1900, 250, "Экономист")
actor(1900, 520, "Бухгалтер")
actor(1900, 800, "Руководитель")
for title in ["Принять партию", "Оформить акт и квитанцию", "Рассчитать зачётный вес"]:
    connect_actor(220, 300, title)
connect_actor(220, 570, "Ввести показатели качества")
connect_actor(220, 570, "Определить сортность")
connect_actor(220, 330, "Войти в систему / 2FA")
connect_actor(220, 330, "Оставить заявку на доступ")
connect_actor(1900, 300, "Оформить акт и квитанцию")
connect_actor(1900, 300, "Рассчитать зачётный вес")
connect_actor(1900, 570, "Провести платёж")
connect_actor(1900, 570, "Построить отчёт")
connect_actor(1900, 850, "Построить отчёт")
connect_actor(1900, 850, "Управлять пользователями")
# include
arrow(d, [(1010, 650), (1050, 650)], dashed=True, head=True)
d.text((1012, 610), "«include»", font=F(18), fill=BLACK)
save(img, "usecase_v4.png")

# ================= 6. Последовательность =================
img, d = canvas()
actors = ["Приёмщик", "Система", "Лаборатория", "Экономист", "Бухгалтерия"]
xs = [180, 640, 1100, 1560, 2020]
for x, name in zip(xs, actors):
    box(d, x - 110, 60, 220, 70, name, 24, True, radius=0)
    d.line([x, 130, x, 1320], fill=BLACK, width=2) if False else None
    # пунктирная линия жизни
    for y in range(130, 1320, 18):
        d.line([x, y, x, min(y + 10, 1320)], fill=BLACK, width=2)
# активации
for x, y1, y2 in [(640, 240, 1100), (1100, 420, 560), (1560, 660, 820), (2020, 820, 980)]:
    d.rectangle([x - 10, y1, x + 10, y2], fill=GRAY, outline=BLACK, width=2)


def msg(y, src, dst, text, num, dashed=False):
    x1, x2 = (xs[src], xs[dst]) if isinstance(src, int) else (src, dst)
    if isinstance(src, int):
        x1, x2 = xs[src], xs[dst]
        arrow(d, [(x1, y), (x2, y)], dashed=dashed)
        tx = min(x1, x2) + abs(x2 - x1) / 2
    else:
        tx = (x1 + x2) / 2
    label = f"{num}. {text}"
    tw = d.textlength(label, font=F(21))
    d.rectangle([tx - tw / 2 - 6, y - 34, tx + tw / 2 + 6, y - 4], fill=WHITE)
    d.text((tx - tw / 2, y - 31), label, font=F(21), fill=BLACK)


msg(250, 0, 1, "Создать партию (ТТН, вес)", 1)
# self message система
x = xs[1]
arrow(d, [(x, 330), (x + 90, 330), (x + 90, 380), (x, 380)])
tw = d.textlength("2. Рассчитать зачётный вес", font=F(21))
d.text((x + 100, 335), "2. Рассчитать зачётный вес", font=F(21), fill=BLACK)
msg(470, 1, 2, "Передать партию", 3)
msg(560, 2, 1, "Внести показатели качества", 4)
x = xs[1]
arrow(d, [(x, 640), (x + 90, 640), (x + 90, 690), (x, 690)])
d.text((x + 100, 645), "5. Определить сорт по СТБ", font=F(21), fill=BLACK)
msg(760, 1, 3, "Передать акт приёмки", 6)
msg(850, 3, 1, "Подтвердить акт", 7)
msg(940, 1, 4, "Сформировать квитанцию", 8)
msg(1030, 4, 1, "Зарегистрировать платёж", 9)
msg(1130, 1, 4, "Квитанция и реестр", 10, dashed=True)
msg(1220, 1, 0, "Уведомление о приёмке", 11, dashed=True)
save(img, "sequence_v4.png")

# ================= 7. ER-схемы (ч/б) =================
HEADFILL = (225, 225, 225)


def er_table(d, x, y, title, fields, width=430, row_h=34, head_h=48):
    h = head_h + row_h * len(fields)
    d.rectangle([x, y, x + width, y + h], fill=WHITE, outline=BLACK, width=3)
    d.rectangle([x, y, x + width, y + head_h], fill=HEADFILL, outline=BLACK, width=3)
    d.text((x + 12, y + 11), title, font=F(23, True), fill=BLACK)
    yy = y + head_h
    for name, key in fields:
        if key == "PK":
            d.rectangle([x + 8, yy + 4, x + 48, yy + row_h - 4], fill=HEADFILL, outline=BLACK, width=1)
            d.text((x + 13, yy + 7), "PK", font=F(16, True), fill=BLACK)
        elif key == "FK":
            d.rectangle([x + 8, yy + 4, x + 48, yy + row_h - 4], outline=BLACK, width=1)
            d.text((x + 14, yy + 7), "FK", font=F(16, True), fill=BLACK)
        d.text((x + 56, yy + 7), name, font=F(20, key == "PK"), fill=BLACK)
        yy += row_h
        d.line([x, yy, x + width, yy], fill=LGRAY, width=1)
    return (x, y, x + width, y + h)


def rel(d, p1, p2, route=None):
    pts = route or [p1, p2]
    for i in range(len(pts) - 1):
        d.line([pts[i], pts[i + 1]], fill=BLACK, width=3)
    # 1
    ex, ey = pts[0]
    d.rectangle([ex - 12, ey - 20, ex + 12, ey + 4], fill=WHITE, outline=BLACK, width=1)
    d.text((ex - 6, ey - 19), "1", font=F(19, True), fill=BLACK)
    # N + лапка
    x1, y1 = pts[-2]
    x2, y2 = pts[-1]
    ang = math.atan2(y2 - y1, x2 - x1)
    px, py = -math.sin(ang), math.cos(ang)
    bx, by = x2 - math.cos(ang) * 28, y2 - math.sin(ang) * 28
    for off in (-14, 0, 14):
        d.line([bx, by, x2 + px * off, y2 + py * off], fill=BLACK, width=3)
    d.rectangle([x2 - 10, y2 - 36, x2 + 14, y2 - 12], fill=WHITE, outline=BLACK, width=1)
    d.text((x2 - 4, y2 - 34), "N", font=F(19, True), fill=BLACK)


# --- 7.1 Приёмка ---
img, d = canvas()
t_sup = er_table(d, 40, 180, "suppliers", [("id", "PK"), ("name", None), ("unp", None),
                                           ("region", None), ("base_fat_percent", None),
                                           ("base_price_per_kg", None), ("is_active", None)])
t_norm = er_table(d, 40, 620, "quality_norms", [("id", "PK"), ("name", None), ("document", None),
                                                ("effective_from", None), ("is_active", None), ("norms", None)])
t_batch = er_table(d, 620, 120, "raw_batches", [("id", "PK"), ("batch_no", None), ("supplier_id", "FK"),
                                                ("norms_id", "FK"), ("arrival_datetime", None),
                                                ("machine_number", None), ("physical_weight_kg", None),
                                                ("fat_percent", None), ("protein_percent", None),
                                                ("grade", None), ("credited_weight_kg", None),
                                                ("status", None)], width=470)
t_qi = er_table(d, 1320, 120, "quality_indicators", [("id", "PK"), ("batch_id", "FK"), ("name", None),
                                                     ("value", None), ("unit", None),
                                                     ("recorded_by", "FK"), ("source", None)])
t_acc = er_table(d, 1320, 500, "acceptances", [("id", "PK"), ("doc_number", None), ("batch_id", "FK"),
                                               ("supplier_id", "FK"), ("grade", None),
                                               ("credited_weight_kg", None), ("total_amount", None),
                                               ("is_confirmed", None)])
t_rec = er_table(d, 620, 760, "receipts", [("id", "PK"), ("number", None), ("batch_id", "FK"),
                                           ("supplier_id", "FK"), ("acceptance_id", "FK"), ("amount", None)])
t_dis = er_table(d, 1320, 900, "discrepancy_acts", [("id", "PK"), ("act_number", None), ("batch_id", "FK"),
                                                    ("kind", None), ("reason", None), ("status", None)])
rel(d, (470, 220), (620, 220))
rel(d, (1090, 200), (1320, 200))
rel(d, (470, 680), (620, 300), [(470, 680), (560, 680), (560, 180), (620, 180)])
rel(d, (1090, 340), (1320, 560))
rel(d, (470, 280), (1320, 560), [(470, 280), (510, 280), (510, 1120), (1240, 1120), (1240, 620), (1320, 620)])
rel(d, (1090, 800), (1320, 980), [(1090, 800), (1200, 800), (1200, 1010), (1320, 1010)])
rel(d, (1090, 300), (1090, 760), [(1090, 300), (1090, 760)])
rel(d, (1510, 330), (1510, 500))
save(img, "er_core_v4.png")

# --- 7.2 Расчёты, продукция ---
img, d = canvas()
t_sup = er_table(d, 40, 200, "suppliers", [("id", "PK"), ("name", None), ("region", None),
                                           ("contract_number", None), ("base_price_per_kg", None)])
t_set = er_table(d, 620, 100, "settlements", [("id", "PK"), ("supplier_id", "FK"), ("period", None),
                                              ("payment_date", None), ("accrued_amount", None),
                                              ("paid_amount", None), ("debt_amount", None)])
t_plan = er_table(d, 620, 440, "intake_plans", [("id", "PK"), ("plan_date", None), ("supplier_id", "FK"),
                                                ("planned_weight_kg", None), ("created_by", "FK")])
t_shift = er_table(d, 620, 740, "shifts", [("id", "PK"), ("opened_at", None), ("closed_at", None),
                                           ("opened_by", "FK"), ("closed_by", "FK"), ("is_open", None)])
t_prod = er_table(d, 1320, 100, "products_batches", [("id", "PK"), ("batch_number", None),
                                                     ("product_name", None), ("production_date", None),
                                                     ("line", None), ("quantity_kg", None)])
t_link = er_table(d, 1320, 440, "raw_batch_product_batch", [("id", "PK"), ("raw_batch_id", "FK"),
                                                            ("product_batch_id", "FK"), ("quantity_kg", None)])
t_int = er_table(d, 1320, 760, "integration_log", [("id", "PK"), ("system", None), ("operation", None),
                                                   ("entity_type", None), ("entity_id", None),
                                                   ("status", None), ("attempt_count", None)])
t_user = er_table(d, 40, 700, "users", [("id", "PK"), ("login", None), ("role", None)], width=300)
t_ref = er_table(d, 1320, 1100, "raw_batches (З.1)", [("id", "PK"), ("batch_no", None)], width=330)
rel(d, (470, 260), (620, 240))
rel(d, (470, 340), (620, 480), [(470, 340), (560, 340), (560, 480), (620, 480)])
rel(d, (1090, 800), (1320, 800), [(1090, 800), (1140, 800), (1140, 810), (1220, 810), (1220, 800), (1320, 800)]) if False else None
rel(d, (1620, 440), (1620, 380), [(1620, 440), (1620, 380)])
rel(d, (1320, 540), (1090, 540), [(1320, 540), (1090, 540)]) if False else None
rel(d, (1650, 560), (1650, 760), [(1650, 560), (1650, 620), (1600, 620), (1600, 760)]) if False else None
rel(d, (340, 760), (620, 800), [(340, 760), (480, 760), (480, 800), (620, 800)])
rel(d, (1620, 340), (1620, 440))
save(img, "er_settlements_v4.png")

# --- 7.3 Пользователи ---
img, d = canvas()
t_user = er_table(d, 40, 180, "users", [("id", "PK"), ("login", None), ("full_name", None),
                                        ("role", None), ("is_active", None), ("totp_enabled", None)])
t_role = er_table(d, 40, 620, "role_permissions", [("role", "PK"), ("permission", "PK")], width=340)
t_sess = er_table(d, 620, 100, "user_sessions", [("id", "PK"), ("jti", None), ("user_id", "FK"),
                                                 ("ip_address", None), ("expires_at", None),
                                                 ("revoked_at", None)])
t_login = er_table(d, 620, 400, "login_events", [("id", "PK"), ("login", None), ("user_id", "FK"),
                                                ("success", None), ("ip_address", None), ("created_at", None)])
t_notif = er_table(d, 620, 700, "user_notifications", [("id", "PK"), ("user_id", "FK"), ("email", None),
                                                      ("telegram_chat_id", None), ("is_active", None)])
t_reset = er_table(d, 620, 1000, "password_resets", [("id", "PK"), ("user_id", "FK"), ("token_hash", None),
                                                     ("expires_at", None)])
t_req = er_table(d, 1320, 100, "registration_requests", [("id", "PK"), ("full_name", None), ("email", None),
                                                         ("desired_role", None), ("status", None),
                                                         ("processed_by", "FK"), ("user_id", "FK")])
t_audit = er_table(d, 1320, 440, "audit_log", [("id", "PK"), ("user_id", None), ("user_login", None),
                                               ("action", None), ("entity_type", None), ("entity_id", None)])
t_feed = er_table(d, 1320, 760, "notification_feed", [("id", "PK"), ("user_id", "FK"), ("event", None),
                                                      ("subject", None)])
t_draft = er_table(d, 1320, 1040, "batch_drafts", [("id", "PK"), ("user_id", "FK"), ("draft_key", None)])
# ствол связей от users
trunk_x = 540
d.line([470, 260, trunk_x, 260], fill=BLACK, width=3)
d.line([trunk_x, 260, trunk_x, 1080], fill=BLACK, width=3)
for target_y, tx in [(180, 620), (460, 620), (760, 620), (1060, 620), (160, 1320), (500, 1320), (820, 1320), (1100, 1320)]:
    d.line([trunk_x, target_y + 80, tx, target_y + 80], fill=BLACK, width=3)
    rel(d, (trunk_x, target_y + 80), (tx, target_y + 80)) if False else None
    ex, ey = tx, target_y + 80
    d.rectangle([ex - 12, ey - 20, ex + 12, ey + 4], fill=WHITE, outline=BLACK, width=1)
    d.text((ex - 6, ey - 19), "N", font=F(19, True), fill=BLACK)
    d.line([ex - 14, ey - 14, ex - 34, ey - 4], fill=BLACK, width=3)
    d.line([ex - 14, ey, ex - 34, ey], fill=BLACK, width=3)
    d.line([ex - 14, ey + 14, ex - 34, ey + 4], fill=BLACK, width=3)
# users - role_permissions
d.line([300, 420, 300, 560, 210, 560, 210, 620], fill=BLACK, width=3)
d.rectangle([150, 560, 174, 584], fill=WHITE, outline=BLACK, width=1)
d.text((156, 562), "1", font=F(19, True), fill=BLACK)
d.rectangle([198, 560, 222, 584], fill=WHITE, outline=BLACK, width=1)
d.text((204, 562), "N", font=F(19, True), fill=BLACK)
save(img, "er_users_v4.png")

print("готово:", OUT)
