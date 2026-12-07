# -*- coding: utf-8 -*-
"""Экспорт истории переписки из журнала сессии DSH в Markdown и DOCX."""
import json
import re
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

SRC = Path(r"C:\moloko\.build\session.jsonl")
OUT_DIR = Path(r"C:\moloko\Документация\Переписка")
OUT_DIR.mkdir(parents=True, exist_ok=True)

def _load_secrets() -> dict[str, str]:
    """Собирает секреты из .env, чтобы не хранить их в коде."""
    result: dict[str, str] = {}
    env_path = Path(r"C:\moloko\.env")
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" not in line or line.strip().startswith("#"):
                continue
            key, _, value = line.partition("=")
            key = key.strip().upper()
            value = value.strip().strip('"').strip("'")
            if len(value) >= 6 and any(word in key for word in ("PASSWORD", "TOKEN", "SECRET", "KEY")):
                result[value] = "[секрет скрыт]"
    return result


SECRETS = _load_secrets()
SECRET_PATTERNS = [
    (re.compile(r"ghp_[A-Za-z0-9]{20,}"), "[токен GitHub скрыт]"),
    (re.compile(r"tak_[A-Za-z0-9]+"), "[ключ Tuna скрыт]"),
    (re.compile(r"Milk-[A-Za-z0-9]{8,}"), "[пароль администратора скрыт]"),
    (re.compile(r"(?:Recv|Lab|Econ|Acc|Mgr)-[A-Za-z0-9]{6,}"), "[пароль пользователя скрыт]"),
    (re.compile(r"(?i)qwerty"), "[пароль БД скрыт]"),
    (re.compile(r"://([^:/@\s]+):([^@\s]+)@"), r"://\1:[пароль скрыт]@"),
]


def clean(text: str) -> str:
    """Убирает управляющие символы и скрывает пароли/токены."""
    text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or ord(ch) >= 32)
    for secret, replacement in SECRETS.items():
        text = text.replace(secret, replacement)
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


turns: dict[int, dict] = {}
current_turn = 0

with SRC.open(encoding="utf-8") as handle:
    for line in handle:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("type")
        data = event.get("data") or {}
        if kind == "turn/start":
            current_turn = int(data.get("turn") or current_turn + 1)
            turns.setdefault(current_turn, {"user": [], "assistant": [], "summary": []})
        elif kind == "user/message":
            text = "\n".join(part.get("text", "") for part in data.get("content", []) if part.get("type") == "text").strip()
            if text:
                turns.setdefault(current_turn, {"user": [], "assistant": [], "summary": []})["user"].append(text)
        elif kind == "assistant/message":
            message = data.get("message") or {}
            text = "\n".join(part.get("text", "") for part in message.get("content", []) if part.get("type") == "text").strip()
            if text:
                turns.setdefault(current_turn, {"user": [], "assistant": [], "summary": []})["assistant"].append(text)
        elif kind == "compaction/summary":
            text = "\n".join(part.get("text", "") for part in data.get("summary", []) if part.get("type") == "text").strip()
            if text:
                turns.setdefault(current_turn, {"user": [], "assistant": [], "summary": []})["summary"].append(text)

lines = [
    "# История переписки по проекту «Учёт поставок сырья»",
    "",
    f"Дата выгрузки: {datetime.now().strftime('%d.%m.%Y %H:%M')}",
    "Проект: C:\\moloko — FastAPI + PostgreSQL, сайт филиала «Сморгонские молочные продукты».",
    "",
    "> Ниже приведены запросы заказчика и ответы ассистента в хронологическом порядке.",
    "",
]
total = 0
for number in sorted(turns):
    entry = turns[number]
    if not entry["user"] and not entry["assistant"]:
        continue
    lines.append(f"## Ход {number}")
    lines.append("")
    for text in entry["user"]:
        lines.append("**Заказчик:**")
        lines.append("")
        lines.append(clean(text)[:6000])
        lines.append("")
    for text in entry["assistant"]:
        trimmed = clean(text)[:6000]
        if len(text) > 6000:
            trimmed += "\n\n_(фрагмент ответа сокращён)_"
        lines.append("**Ассистент:**")
        lines.append("")
        lines.append(trimmed)
        lines.append("")
    total += 1

md = "\n".join(lines)
(OUT_DIR / "История_переписки.md").write_text(md, encoding="utf-8")
print("Markdown:", len(md), "символов,", total, "ходов")

# DOCX
doc = Document()
section = doc.sections[0]
section.left_margin, section.right_margin = Cm(2.5), Cm(1.5)
style = doc.styles["Normal"]
style.font.name = "Times New Roman"
style.font.size = Pt(12)
style.paragraph_format.line_spacing = 1.3

title = doc.add_paragraph()
title.alignment = WD_ALIGN_PARAGRAPH.CENTER
run = title.add_run("ИСТОРИЯ ПЕРЕПИСКИ ПО ПРОЕКТУ")
run.bold = True
run.font.size = Pt(16)

for number in sorted(turns):
    entry = turns[number]
    if not entry["user"] and not entry["assistant"]:
        continue
    head = doc.add_paragraph()
    run = head.add_run(f"Ход {number}")
    run.bold = True
    run.font.size = Pt(13)
    for text in entry["user"]:
        label = doc.add_paragraph()
        run = label.add_run("Заказчик:")
        run.bold = True
        body = doc.add_paragraph(clean(text)[:6000])
        body.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    for text in entry["assistant"]:
        label = doc.add_paragraph()
        run = label.add_run("Ассистент:")
        run.bold = True
        chunk = clean(text)[:6000]
        if len(text) > 6000:
            chunk += " …"
        body = doc.add_paragraph(chunk)
        body.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

path = OUT_DIR / "История_переписки.docx"
doc.save(path)
print("DOCX:", round(path.stat().st_size / 1024), "КБ")
