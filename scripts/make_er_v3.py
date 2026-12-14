# -*- coding: utf-8 -*-
"""Детальные ER-схемы (Pillow): 3 листа, ключи PK/FK, связи 1:N, нотация «воронья лапка»."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(r"C:\moloko\Документация\Приложения_Жабинский\images")
OUT.mkdir(parents=True, exist_ok=True)

W, H = 2400, 1500
BG = (255, 255, 255)
HEAD = (20, 86, 66)
ROW_A = (255, 255, 255)
ROW_B = (240, 247, 243)
BORDER = (50, 80, 70)
TEXT = (25, 35, 45)
MUTED = (95, 110, 120)
LINE = (60, 75, 90)
PK = (196, 140, 20)
FK = (30, 90, 160)
FONT = "C:/Windows/Fonts/arial.ttf"
FONT_B = "C:/Windows/Fonts/arialbd.ttf"


def f(size, bold=False):
    return ImageFont.truetype(FONT_B if bold else FONT, size)


def make_canvas(title):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 86], fill=(238, 246, 242))
    d.text((34, 22), title, font=f(36, True), fill=HEAD)
    return img, d


def draw_table(d, x, y, title, fields, width=440, row_h=38, head_h=54, subgroup=None):
    height = head_h + row_h * len(fields) + (44 if subgroup else 0)
    d.rounded_rectangle([x, y, x + width, y + height], radius=12, fill=(255, 255, 255), outline=BORDER, width=4)
    d.rounded_rectangle([x, y, x + width, y + head_h], radius=12, fill=HEAD, outline=HEAD, width=4)
    d.rectangle([x, y + head_h - 12, x + width, y + head_h], fill=HEAD)
    d.text((x + 16, y + 14), title, font=f(24, True), fill=(255, 255, 255))
    yy = y + head_h
    for i, (name, key) in enumerate(fields):
        fill = ROW_B if i % 2 else ROW_A
        d.rectangle([x + 2, yy, x + width - 2, yy + row_h], fill=fill)
        d.line([x, yy, x + width, yy], fill=(210, 220, 215), width=1)
        if key == "PK":
            d.rounded_rectangle([x + 10, yy + 7, x + 52, yy + row_h - 7], radius=5, fill=(250, 238, 205))
            d.text((x + 18, yy + 9), "PK", font=f(17, True), fill=PK)
        elif key == "FK":
            d.rounded_rectangle([x + 10, yy + 7, x + 52, yy + row_h - 7], radius=5, fill=(215, 232, 250))
            d.text((x + 18, yy + 9), "FK", font=f(17, True), fill=FK)
        d.text((x + 62, yy + 7), name, font=f(21, key == "PK"), fill=TEXT)
        yy += row_h
    if subgroup:
        d.line([x, yy, x + width, yy], fill=(190, 205, 200), width=1)
        d.text((x + 16, yy + 8), subgroup, font=f(18, False), fill=MUTED)
        yy += 44
    return (x, y, x + width, y + height)


def crow_foot(d, x, y, dx, dy, size=16):
    """Рисует «воронью лапку» в точке (x,y) в направлении dx,dy (единичный вектор)."""
    # перпендикуляр
    px, py = -dy, dx
    # три линии от точки на расстоянии 2*size к основанию
    bx, by = x - dx * size * 1.6, y - dy * size * 1.6
    for offset in (-1, 0, 1):
        ex = x + px * size * offset
        ey = y + py * size * offset
        d.line([bx, by, ex, ey], fill=LINE, width=4)


def relation(d, start, end, many=True, label_one="1", label_many="N", route=None):
    """Связь между точками start (сторона 1) и end (сторона N)."""
    pts = route or [start, end]
    # сегменты
    for i in range(len(pts) - 1):
        d.line([pts[i], pts[i + 1]], fill=LINE, width=4)
    # «воронья лапка» на конце end
    if many:
        x1, y1 = pts[-2]
        x2, y2 = pts[-1]
        import math
        dx, dy = x2 - x1, y2 - y1
        length = max(1, math.hypot(dx, dy))
        crow_foot(d, x2, y2, dx / length, dy / length)
    # подпись 1 у начала
    sx, sy = pts[0]
    d.ellipse([sx - 16, sy - 16, sx + 16, sy + 16], fill=(255, 255, 255), outline=LINE, width=3)
    d.text((sx - 8, sy - 12), "1", font=f(19, True), fill=LINE)
    # подпись N у конца
    ex, ey = pts[-1]
    d.ellipse([ex + 10, ey - 22, ex + 44, ey + 10], fill=(255, 255, 255), outline=LINE, width=3)
    d.text((ex + 19, ey - 19), "N", font=f(18, True), fill=LINE)


def caption(d, text):
    d.text((W / 2 - d.textlength(text, font=f(28, True)) / 2, H - 62), text, font=f(28, True), fill=TEXT)


# ================= лист 1: приёмка и лаборатория =================
img, d = make_canvas("ER-диаграмма 1. Приёмка сырья и лабораторный контроль")
t_sup = draw_table(d, 40, 190, "suppliers", [
    ("id", "PK"), ("name", None), ("unp", None), ("region", None),
    ("base_fat_percent", None), ("base_price_per_kg", None), ("is_active", None)])
t_norm = draw_table(d, 40, 620, "quality_norms", [
    ("id", "PK"), ("name", None), ("document", None), ("effective_from", None),
    ("is_active", None), ("norms (JSON)", None)])
t_batch = draw_table(d, 760, 120, "raw_batches", [
    ("id", "PK"), ("batch_no", None), ("supplier_id", "FK"), ("norms_id", "FK"),
    ("arrival_datetime", None), ("machine_number", None), ("physical_weight_kg", None),
    ("fat_percent", None), ("protein_percent", None), ("grade", None),
    ("credited_weight_kg", None), ("status", None)], width=500, row_h=40)
t_qi = draw_table(d, 1580, 110, "quality_indicators", [
    ("id", "PK"), ("batch_id", "FK"), ("name", None),
    ("value", None), ("unit", None), ("recorded_by", "FK"), ("source", None)])
t_acc = draw_table(d, 1580, 490, "acceptances", [
    ("id", "PK"), ("doc_number", None), ("batch_id", "FK"), ("supplier_id", "FK"),
    ("grade", None), ("credited_weight_kg", None), ("total_amount", None),
    ("is_confirmed", None)])
t_rec = draw_table(d, 760, 720, "receipts", [
    ("id", "PK"), ("number", None), ("batch_id", "FK"), ("supplier_id", "FK"),
    ("acceptance_id", "FK"), ("amount", None)])
t_dis = draw_table(d, 1580, 890, "discrepancy_acts", [
    ("id", "PK"), ("act_number", None), ("batch_id", "FK"), ("kind", None),
    ("reason", None), ("status", None)])

relation(d, (480, 240), (760, 200))
relation(d, (1260, 240), (1580, 240))
relation(d, (480, 660), (760, 240), route=[(480, 660), (620, 660), (620, 160), (760, 160)])
relation(d, (1260, 320), (1580, 560))
relation(d, (480, 300), (1580, 560), route=[(480, 300), (520, 300), (520, 950), (1480, 950), (1480, 620), (1580, 620)])
relation(d, (1260, 800), (1580, 980), route=[(1260, 800), (1400, 800), (1400, 1020), (1580, 1020)])
relation(d, (1830, 360), (1830, 490))
relation(d, (1780, 700), (1580, 780), route=[(1780, 700), (1500, 700), (1500, 760), (1580, 960), (1420, 960), (1420, 800), (1380, 800)])
caption(d, "Рисунок З.1 — Приёмка сырья и лабораторный контроль")
img.save(OUT / "er_core.png")
print("er_core.png", img.size)

# ================= лист 2: расчёты, продукция, планы =================
img, d = make_canvas("ER-диаграмма 2. Взаиморасчёты, продукция и планы")
t_sup = draw_table(d, 40, 220, "suppliers", [
    ("id", "PK"), ("name", None), ("unp", None), ("region", None),
    ("contract_number", None), ("base_price_per_kg", None)])
t_set = draw_table(d, 760, 120, "settlements", [
    ("id", "PK"), ("supplier_id", "FK"), ("period", None), ("payment_date", None),
    ("accrued_amount", None), ("paid_amount", None), ("debt_amount", None)])
t_plan = draw_table(d, 760, 490, "intake_plans", [
    ("id", "PK"), ("plan_date", None), ("supplier_id", "FK"),
    ("planned_weight_kg", None), ("created_by", "FK")])
t_shift = draw_table(d, 760, 820, "shifts", [
    ("id", "PK"), ("opened_at", None), ("closed_at", None),
    ("opened_by", "FK"), ("closed_by", "FK"), ("is_open", None)])
t_prod = draw_table(d, 1580, 110, "products_batches", [
    ("id", "PK"), ("batch_number", None), ("product_name", None),
    ("production_date", None), ("line", None), ("quantity_kg", None)])
t_link = draw_table(d, 1580, 470, "raw_batch_product_batch", [
    ("id", "PK"), ("raw_batch_id", "FK"), ("product_batch_id", "FK"), ("quantity_kg", None)])
t_int = draw_table(d, 1580, 800, "integration_log", [
    ("id", "PK"), ("system", None), ("direction", None), ("operation", None),
    ("entity_type", None), ("entity_id", None), ("status", None), ("attempt_count", None)])
t_ref = draw_table(d, 1170, 1120, "raw_batches (см. З.1)", [
    ("id", "PK"), ("batch_no", None), ("supplier_id", "FK")], width=360)
relation(d, (480, 260), (760, 240))
relation(d, (480, 340), (760, 540), route=[(480, 340), (620, 340), (620, 560), (760, 560)])
relation(d, (480, 400), (1170, 1140), route=[(480, 400), (600, 400), (600, 1180), (1170, 1180)])
relation(d, (1580, 540), (962, 1140), route=[(1580, 540), (1500, 540), (1500, 1220), (962, 1220)])
relation(d, (480, 500), (760, 860), route=[(480, 500), (560, 500), (560, 900), (760, 900)])
caption(d, "Рисунок З.2 — Взаиморасчёты, продукция и планы")
img.save(OUT / "er_settlements.png")
print("er_settlements.png", img.size)

# ================= лист 3: пользователи и безопасность =================
img, d = make_canvas("ER-диаграмма 3. Пользователи, доступ и уведомления")
t_user = draw_table(d, 40, 140, "users", [
    ("id", "PK"), ("login", None), ("full_name", None), ("role", None),
    ("is_active", None), ("totp_enabled", None)])
t_role = draw_table(d, 40, 560, "role_permissions", [
    ("role", "PK"), ("permission", "PK")])
t_sess = draw_table(d, 760, 100, "user_sessions", [
    ("id", "PK"), ("jti", None), ("user_id", "FK"), ("ip_address", None),
    ("expires_at", None), ("revoked_at", None)])
t_login = draw_table(d, 760, 440, "login_events", [
    ("id", "PK"), ("login", None), ("user_id", "FK"), ("success", None),
    ("ip_address", None), ("created_at", None)])
t_notif = draw_table(d, 760, 780, "user_notifications", [
    ("id", "PK"), ("user_id", "FK"), ("email", None),
    ("telegram_chat_id", None), ("is_active", None)])
t_reset = draw_table(d, 760, 1120, "password_resets", [
    ("id", "PK"), ("user_id", "FK"), ("token_hash", None), ("expires_at", None)])
t_req = draw_table(d, 1580, 90, "registration_requests", [
    ("id", "PK"), ("full_name", None), ("email", None), ("desired_role", None),
    ("status", None), ("processed_by", "FK"), ("user_id", "FK")])
t_audit = draw_table(d, 1580, 480, "audit_log", [
    ("id", "PK"), ("user_id", None), ("user_login", None),
    ("action", None), ("entity_type", None), ("entity_id", None)])
t_feed = draw_table(d, 1580, 810, "notification_feed", [
    ("id", "PK"), ("user_id", "FK"), ("event", None), ("subject", None)])
t_draft = draw_table(d, 1580, 1110, "batch_drafts", [
    ("id", "PK"), ("user_id", "FK"), ("draft_key", None)])
relation(d, (480, 200), (760, 160))
relation(d, (480, 260), (760, 480))
relation(d, (480, 320), (760, 820))
relation(d, (480, 380), (760, 1160), route=[(480, 380), (620, 380), (620, 1200), (760, 1200)])
relation(d, (480, 600), (760, 160), route=[(480, 600), (650, 600), (650, 140), (760, 140)])
relation(d, (480, 400), (1580, 140), route=[(480, 400), (560, 400), (560, 90), (1520, 90), (1520, 150), (1580, 150)])
relation(d, (480, 420), (1580, 520), route=[(480, 420), (600, 420), (600, 460), (1220, 460), (1220, 520), (1580, 520)])
relation(d, (480, 340), (1580, 850), route=[(480, 340), (560, 340), (560, 700), (1500, 700), (1500, 850), (1580, 850)])
relation(d, (480, 360), (1580, 1150), route=[(480, 360), (540, 360), (540, 1100), (1500, 1100), (1500, 1150), (1580, 1150)])
relation(d, (1260, 200), (1260, 440), route=[(1260, 200), (1260, 440)])
caption(d, "Рисунок З.3 — Пользователи, доступ и уведомления")
img.save(OUT / "er_users.png")
print("er_users.png", img.size)
print("готово:", OUT)
