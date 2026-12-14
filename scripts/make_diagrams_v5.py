# -*- coding: utf-8 -*-
"""v5: аккуратные раскладки без пересечений линий (классы, прецеденты, последовательность, ER)."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(r"C:\moloko\Документация\Приложения_Жабинский\images")
W, H = 2200, 1400
WHITE, BLACK, GRAY, LGRAY = (255, 255, 255), (20, 20, 20), (235, 235, 235), (205, 205, 205)
FONT, FONT_B = "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"


def F(s, b=False):
    return ImageFont.truetype(FONT_B if b else FONT, s)


def wrap(d, text, font, max_w):
    words, lines, cur = text.split(), [], ""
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


def box(d, x, y, w, h, text, size=22, bold=False, header=None, header_h=50):
    d.rectangle([x, y, x + w, y + h], fill=WHITE, outline=BLACK, width=3)
    top = y
    if header:
        d.rectangle([x, y, x + w, y + header_h], fill=GRAY, outline=BLACK, width=3)
        d.text((x + 12, y + 12), header, font=F(min(size, 24), True), fill=BLACK)
        top = y + header_h + 4
    font = F(size, bold)
    lines = []
    for part in text.split("\n"):
        lines.extend(wrap(d, part, font, w - 20))
    lh = size + 7
    cy = top + (y + h - top) / 2 - len(lines) * lh / 2
    for line in lines:
        tw = d.textlength(line, font=font)
        d.text((x + (w - tw) / 2, cy), line, font=font, fill=BLACK)
        cy += lh


def seg(d, pts, dashed=False, width=3):
    for i in range(len(pts) - 1):
        (x1, y1), (x2, y2) = pts[i], pts[i + 1]
        if dashed:
            n = max(1, int(math.hypot(x2 - x1, y2 - y1) / 14))
            for s in range(n):
                t1, t2 = s / n, min(1, (s + 0.5) / n)
                d.line([x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1,
                        x1 + (x2 - x1) * t2, y1 + (y2 - y1) * t2], fill=BLACK, width=width)
        else:
            d.line([x1, y1, x2, y2], fill=BLACK, width=width)


def head(d, pts, open_head=True, size=13):
    (x1, y1), (x2, y2) = pts[-2], pts[-1]
    ang = math.atan2(y2 - y1, x2 - x1)
    if open_head:
        for a in (0.45, -0.45):
            d.line([x2, y2, x2 - size * math.cos(ang - a), y2 - size * math.sin(ang - a)], fill=BLACK, width=3)
    else:
        d.polygon([(x2, y2),
                   (x2 - size * math.cos(ang - 0.42), y2 - size * math.sin(ang - 0.42)),
                   (x2 - size * math.cos(ang + 0.42), y2 - size * math.sin(ang + 0.42))], fill=BLACK)


def arrow(d, pts, dashed=False, label=None, lpos=None, open_head=True, size=22):
    seg(d, pts, dashed)
    head(d, pts, open_head)
    if label:
        tw = d.textlength(label, font=F(size))
        lx, ly = lpos if lpos else ((pts[0][0] + pts[-1][0]) / 2 - tw / 2, (pts[0][1] + pts[-1][1]) / 2 - size - 8)
        d.rectangle([lx - 5, ly - 2, lx + tw + 5, ly + size + 4], fill=WHITE)
        d.text((lx, ly), label, font=F(size), fill=BLACK)


# ================= Классы v5 =================
img = Image.new("RGB", (W, H), WHITE)
d = ImageDraw.Draw(img)


def uml(x, y, title, attrs, methods):
    w = 420
    ah, rh = 58, 30
    h = ah + len(attrs) * rh + 14 + (len(methods) * rh if methods else 0)
    d.rectangle([x, y, x + w, y + h], fill=WHITE, outline=BLACK, width=3)
    d.rectangle([x, y, x + w, y + ah], fill=GRAY, outline=BLACK, width=3)
    tw = d.textlength(title, font=F(22, True))
    d.text((x + w / 2 - tw / 2, y + 15), title, font=F(22, True), fill=BLACK)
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


C = {}
C["sup"] = uml(60, 140, "Поставщик", ["id : bigint", "name : varchar", "unp : varchar",
                                     "region : varchar", "base_price_per_kg : numeric"], ["getPrice()"])
C["batch"] = uml(620, 140, "Партия сырья", ["id : bigint", "batch_no : varchar", "supplier_id : bigint",
                                           "physical_weight_kg : numeric", "grade : varchar",
                                           "status : varchar"], ["calcCreditedWeight()"])
C["act"] = uml(1180, 140, "Акт приёмки", ["id : bigint", "doc_number : varchar", "batch_id : bigint",
                                          "total_amount : numeric", "is_confirmed : bool"], ["confirm()"])
C["rec"] = uml(1740, 140, "Квитанция", ["id : bigint", "number : varchar", "batch_id : bigint",
                                        "amount : numeric"], ["printPDF()"])
C["pay"] = uml(60, 760, "Платёж", ["id : bigint", "supplier_id : bigint", "period : varchar",
                                   "paid_amount : numeric", "debt_amount : numeric"], [])
C["user"] = uml(620, 760, "Пользователь", ["id : bigint", "login : varchar", "role : varchar",
                                           "is_active : bool", "totp_enabled : bool"], ["hasPermission()"])
C["qi"] = uml(1180, 760, "Показатели качества", ["id : bigint", "batch_id : bigint", "name : varchar",
                                                "value : numeric", "unit : varchar"], [])
C["prod"] = uml(1740, 760, "Партия продукции", ["id : bigint", "batch_number : varchar",
                                                "product_name : varchar", "quantity_kg : numeric"], [])


def assoc(a, b, pts, la, lb):
    seg(d, pts)
    d.text((pts[0][0] - 10, pts[0][1] - 30 if pts[0][1] != pts[1][1] else pts[0][1] + 4),
           la, font=F(20), fill=BLACK)
    d.text((pts[-1][0] - 10, pts[-1][1] - 30 if pts[-1][1] != pts[-2][1] else pts[-1][1] + 4),
           lb, font=F(20), fill=BLACK)


assoc("sup", "batch", [(480, 240), (620, 240)], "1", "0..*")
assoc("batch", "act", [(1040, 240), (1180, 240)], "1", "0..*")
assoc("act", "rec", [(1600, 240), (1740, 240)], "1", "0..*")
assoc("sup", "pay", [(270, 394), (270, 760)], "1", "0..*")
assoc("user", "batch", [(830, 760), (830, 434)], "0..*", "1")
assoc("batch", "qi", [(900, 434), (900, 700), (1390, 700), (1390, 760)], "1", "0..*")
assoc("act", "prod", [(1460, 394), (1460, 720), (1920, 720), (1920, 760)], "1", "0..*")
img.save(OUT / "class_v5.png")
print("class_v5.png")

# ================= Прецеденты v5 =================
img = Image.new("RGB", (W, H), WHITE)
d = ImageDraw.Draw(img)
d.rectangle([500, 70, 1700, 1320], outline=BLACK, width=3)
tw = d.textlength("Система учёта поставок сырья", font=F(28, True))
d.text((1100 - tw / 2, 90), "Система учёта поставок сырья", font=F(28, True), fill=BLACK)
uc = {}


def usecase(x, y, text, key):
    w, h = 400, 92
    d.ellipse([x, y, x + w, y + h], outline=BLACK, width=3, fill=WHITE)
    font = F(21)
    lines = wrap(d, text, font, w - 50)
    cy = y + h / 2 - len(lines) * 14
    for line in lines:
        lw = d.textlength(line, font=font)
        d.text((x + w / 2 - lw / 2, cy), line, font=font, fill=BLACK)
        cy += 28
    uc[key] = (x, y, w, h)


usecase(620, 170, "Войти в систему / 2FA", "login")
usecase(620, 320, "Оставить заявку на доступ", "request")
usecase(620, 470, "Принять партию", "accept")
usecase(620, 620, "Ввести показатели качества", "quality")
usecase(620, 770, "Определить сортность", "grade")
usecase(1120, 170, "Оформить акт и квитанцию", "act")
usecase(1120, 320, "Рассчитать зачётный вес", "calc")
usecase(1120, 470, "Провести платёж", "pay")
usecase(1120, 620, "Построить отчёт", "report")
usecase(1120, 770, "Управлять пользователями", "users")


def actor(x, y, name):
    d.ellipse([x - 23, y - 86, x + 23, y - 40], outline=BLACK, width=3)
    d.line([x, y - 40, x, y + 30], fill=BLACK, width=3)
    d.line([x - 45, y - 12, x + 45, y - 12], fill=BLACK, width=3)
    d.line([x, y + 30, x - 32, y + 82], fill=BLACK, width=3)
    d.line([x, y + 30, x + 32, y + 82], fill=BLACK, width=3)
    tw = d.textlength(name, font=F(23, True))
    d.text((x - tw / 2, y + 92), name, font=F(23, True), fill=BLACK)


def connect(ax, ay, key, side):
    ux, uy, uw, uh = uc[key]
    cy = uy + uh / 2
    if side == "left":
        tx = ux
        d.line([ax + 20, ay, tx, cy], fill=BLACK, width=2)
    else:
        tx = ux + uw
        d.line([ax - 20, ay, tx, cy], fill=BLACK, width=2)


actor(220, 260, "Пользователь")
actor(220, 560, "Приёмщик")
actor(220, 760, "Лаборант")
actor(1900, 260, "Экономист")
actor(1900, 560, "Бухгалтер")
actor(1900, 800, "Руководитель")
connect(220, 260, "login", "left")
connect(220, 260, "request", "left")
connect(220, 560, "accept", "left")
connect(220, 760, "quality", "left")
connect(220, 760, "grade", "left")
connect(1900, 260, "act", "right")
connect(1900, 260, "calc", "right")
connect(1900, 560, "pay", "right")
connect(1900, 560, "report", "right")
connect(1900, 800, "report", "right")
connect(1900, 800, "users", "right")
# include
arrow(d, [(820, 712), (820, 770)], dashed=True, label="«include»", lpos=(840, 720), size=18)
img.save(OUT / "usecase_v5.png")
print("usecase_v5.png")

# ================= Последовательность v5 =================
img = Image.new("RGB", (W, H), WHITE)
d = ImageDraw.Draw(img)
names = ["Приёмщик", "Система", "Лаборатория", "Экономист", "Бухгалтерия"]
xs = [200, 650, 1100, 1550, 1990]
for x, n in zip(xs, names):
    box(d, x - 110, 60, 220, 64, n, 23, True)
    for y in range(124, 1330, 18):
        d.line([x, y, x, min(y + 10, 1330)], fill=BLACK, width=2)
for x, y1, y2 in [(650, 230, 1180), (1100, 440, 590), (1550, 690, 850), (1990, 850, 1010)]:
    d.rectangle([x - 9, y1, x + 9, y2], fill=GRAY, outline=BLACK, width=2)


def msg(y, src, dst, text, num, dashed=False):
    x1, x2 = xs[src], xs[dst]
    arrow(d, [(x1, y), (x2, y)], dashed=dashed, open_head=True)
    label = f"{num}. {text}"
    tw = d.textlength(label, font=F(21))
    d.rectangle([(x1 + x2) / 2 - tw / 2 - 8, y - 36, (x1 + x2) / 2 + tw / 2 + 8, y - 4], fill=WHITE)
    d.text(((x1 + x2) / 2 - tw / 2, y - 32), label, font=F(21), fill=BLACK)


def self_msg(y, idx, text, num):
    x = xs[idx]
    arrow(d, [(x, y), (x + 95, y), (x + 95, y + 48), (x, y + 48)], open_head=True)
    label = f"{num}. {text}"
    tw = d.textlength(label, font=F(21))
    d.rectangle([x + 105, y + 6, x + 105 + tw + 8, y + 38], fill=WHITE)
    d.text((x + 108, y + 9), label, font=F(21), fill=BLACK)


msg(230, 0, 1, "Создать партию (ТТН, вес)", 1)
self_msg(320, 1, "Рассчитать зачётный вес", 2)
msg(470, 1, 2, "Передать партию", 3)
msg(560, 2, 1, "Внести показатели качества", 4)
self_msg(650, 1, "Определить сорт по СТБ", 5)
msg(770, 1, 3, "Передать акт приёмки", 6)
msg(860, 3, 1, "Подтвердить акт", 7)
msg(950, 1, 4, "Сформировать квитанцию", 8)
msg(1040, 4, 1, "Зарегистрировать платёж", 9)
msg(1130, 1, 4, "Квитанция и реестр", 10, dashed=True)
msg(1220, 1, 0, "Уведомление о приёмке", 11, dashed=True)
img.save(OUT / "sequence_v5.png")
print("sequence_v5.png")

# ================= ER v5 =================
HEADFILL = (228, 228, 228)


def er(d, x, y, title, fields, width=430, row_h=33, head_h=46):
    h = head_h + row_h * len(fields)
    d.rectangle([x, y, x + width, y + h], fill=WHITE, outline=BLACK, width=3)
    d.rectangle([x, y, x + width, y + head_h], fill=HEADFILL, outline=BLACK, width=3)
    d.text((x + 12, y + 10), title, font=F(22, True), fill=BLACK)
    yy = y + head_h
    for name, key in fields:
        if key in ("PK", "FK"):
            d.rectangle([x + 8, yy + 4, x + 48, yy + row_h - 4], fill=WHITE, outline=BLACK, width=1)
            d.text((x + 13, yy + 6), key, font=F(15, True), fill=BLACK)
        d.text((x + 56, yy + 6), name, font=F(19, key == "PK"), fill=BLACK)
        yy += row_h
        d.line([x, yy, x + width, yy], fill=LGRAY, width=1)
    return (x, y, x + width, y + h)


def rel(d, pts, many=True, l1=True, ln=True):
    seg(d, pts)
    ex, ey = pts[0]
    if l1:
        d.rectangle([ex - 11, ey - 19, ex + 11, ey + 4], fill=WHITE, outline=BLACK, width=1)
        d.text((ex - 6, ey - 18), "1", font=F(18, True), fill=BLACK)
    if many:
        x1, y1 = pts[-2]
        x2, y2 = pts[-1]
        ang = math.atan2(y2 - y1, x2 - x1)
        px, py = -math.sin(ang), math.cos(ang)
        bx, by = x2 - math.cos(ang) * 26, y2 - math.sin(ang) * 26
        for off in (-13, 0, 13):
            d.line([bx, by, x2 + px * off, y2 + py * off], fill=BLACK, width=3)
        if ln:
            d.rectangle([x2 - 10, y2 - 34, x2 + 12, y2 - 12], fill=WHITE, outline=BLACK, width=1)
            d.text((x2 - 4, y2 - 32), "N", font=F(18, True), fill=BLACK)


# --- З.1 ---
img = Image.new("RGB", (W, H), WHITE)
d = ImageDraw.Draw(img)
er(d, 40, 160, "suppliers", [("id", "PK"), ("name", None), ("unp", None), ("region", None),
                             ("base_fat_percent", None), ("base_price_per_kg", None), ("is_active", None)])
er(d, 40, 660, "quality_norms", [("id", "PK"), ("name", None), ("document", None),
                                 ("effective_from", None), ("is_active", None), ("norms", None)])
er(d, 620, 110, "raw_batches", [("id", "PK"), ("batch_no", None), ("supplier_id", "FK"), ("norms_id", "FK"),
                                ("arrival_datetime", None), ("machine_number", None), ("physical_weight_kg", None),
                                ("fat_percent", None), ("protein_percent", None), ("grade", None),
                                ("credited_weight_kg", None), ("status", None)], width=470)
er(d, 1320, 110, "quality_indicators", [("id", "PK"), ("batch_id", "FK"), ("name", None), ("value", None),
                                        ("unit", None), ("recorded_by", "FK"), ("source", None)])
er(d, 1320, 440, "acceptances", [("id", "PK"), ("doc_number", None), ("batch_id", "FK"), ("supplier_id", "FK"),
                                 ("grade", None), ("credited_weight_kg", None), ("total_amount", None),
                                 ("is_confirmed", None)])
er(d, 620, 780, "receipts", [("id", "PK"), ("number", None), ("batch_id", "FK"), ("supplier_id", "FK"),
                             ("acceptance_id", "FK"), ("amount", None)], width=470)
er(d, 1320, 860, "discrepancy_acts", [("id", "PK"), ("act_number", None), ("batch_id", "FK"), ("kind", None),
                                      ("reason", None), ("status", None)])
rel(d, [(470, 220), (620, 220)])
rel(d, [(470, 700), (560, 700), (560, 320), (620, 320)])
rel(d, [(1090, 180), (1320, 180)])
rel(d, [(1090, 480), (1285, 480), (1285, 520), (1320, 520)])
rel(d, [(1090, 540), (1245, 540), (1245, 940), (1320, 940)])
rel(d, [(300, 160), (300, 80), (1300, 80), (1300, 440), (1320, 440)])
rel(d, [(855, 566), (855, 780)])
rel(d, [(1750, 600), (1850, 600), (1850, 1150), (1090, 1150), (1090, 900)])
img.save(OUT / "er_core_v5.png")
print("er_core_v5.png")

# --- З.2 ---
img = Image.new("RGB", (W, H), WHITE)
d = ImageDraw.Draw(img)
er(d, 40, 160, "suppliers", [("id", "PK"), ("name", None), ("region", None),
                             ("contract_number", None), ("base_price_per_kg", None)], width=430)
er(d, 40, 560, "users", [("id", "PK"), ("login", None), ("role", None)], width=330)
er(d, 40, 900, "integration_log", [("id", "PK"), ("system", None), ("operation", None),
                                   ("entity_type", None), ("entity_id", None), ("status", None)], width=430)
er(d, 620, 100, "settlements", [("id", "PK"), ("supplier_id", "FK"), ("period", None), ("payment_date", None),
                                ("accrued_amount", None), ("paid_amount", None), ("debt_amount", None)])
er(d, 620, 460, "intake_plans", [("id", "PK"), ("supplier_id", "FK"), ("plan_date", None),
                                 ("planned_weight_kg", None), ("created_by", "FK")])
er(d, 620, 760, "shifts", [("id", "PK"), ("opened_at", None), ("closed_at", None),
                           ("opened_by", "FK"), ("closed_by", "FK"), ("is_open", None)])
er(d, 1320, 100, "products_batches", [("id", "PK"), ("batch_number", None), ("product_name", None),
                                      ("production_date", None), ("line", None), ("quantity_kg", None)])
er(d, 1320, 430, "raw_batch_product_batch", [("id", "PK"), ("raw_batch_id", "FK"),
                                             ("product_batch_id", "FK"), ("quantity_kg", None)])
er(d, 1320, 780, "raw_batches (З.1)", [("id", "PK"), ("batch_no", None)], width=360)
rel(d, [(470, 220), (620, 220)])
rel(d, [(470, 300), (550, 300), (550, 540), (620, 540)])
rel(d, [(370, 620), (480, 620), (480, 860), (620, 860)])
rel(d, [(1535, 340), (1535, 430)])
rel(d, [(1535, 780), (1535, 614)])
img.save(OUT / "er_settlements_v5.png")
print("er_settlements_v5.png")

# --- З.3 ---
img = Image.new("RGB", (W, H), WHITE)
d = ImageDraw.Draw(img)
er(d, 40, 160, "users", [("id", "PK"), ("login", None), ("full_name", None), ("role", None),
                         ("is_active", None), ("totp_enabled", None)], width=430)
er(d, 40, 620, "role_permissions", [("role", "PK"), ("permission", "PK")], width=340)
er(d, 620, 100, "user_sessions", [("id", "PK"), ("jti", None), ("user_id", "FK"), ("ip_address", None),
                                  ("expires_at", None), ("revoked_at", None)])
er(d, 620, 420, "login_events", [("id", "PK"), ("login", None), ("user_id", "FK"), ("success", None),
                                 ("ip_address", None), ("created_at", None)])
er(d, 620, 740, "user_notifications", [("id", "PK"), ("user_id", "FK"), ("email", None),
                                       ("telegram_chat_id", None), ("is_active", None)])
er(d, 620, 1020, "password_resets", [("id", "PK"), ("user_id", "FK"), ("token_hash", None),
                                     ("expires_at", None)])
er(d, 1320, 100, "registration_requests", [("id", "PK"), ("full_name", None), ("email", None),
                                           ("desired_role", None), ("status", None),
                                           ("processed_by", "FK"), ("user_id", "FK")], width=450)
er(d, 1320, 440, "audit_log", [("id", "PK"), ("user_id", None), ("user_login", None),
                               ("action", None), ("entity_type", None), ("entity_id", None)], width=450)
er(d, 1320, 760, "notification_feed", [("id", "PK"), ("user_id", "FK"), ("event", None), ("subject", None)], width=450)
er(d, 1320, 1000, "batch_drafts", [("id", "PK"), ("user_id", "FK"), ("draft_key", None)], width=450)
# users -> col2 (trunk 545)
rel(d, [(470, 280), (545, 280)], many=False, l1=True, ln=False)
for ty in (160, 480, 800, 1080):
    rel(d, [(545, ty), (620, ty)])
d.line([545, 280, 545, 1080], fill=BLACK, width=3)
# users -> col3 (top route 1190)
rel(d, [(250, 160), (250, 70)], many=False, l1=True, ln=False)
seg(d, [(250, 70), (1190, 70), (1190, 1060)])
for ty in (150, 520, 830, 1040):
    rel(d, [(1190, ty), (1320, ty)])
# users -> role_permissions
rel(d, [(250, 412), (250, 620)])
img.save(OUT / "er_users_v5.png")
print("er_users_v5.png")
print("готово:", OUT)
