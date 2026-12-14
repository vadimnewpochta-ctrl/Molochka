# -*- coding: utf-8 -*-
"""Все схемы одним Word-документом + копии приложений с диаграммами."""
import shutil
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

BASE = Path(r"C:\moloko\Документация\Приложения_Шоть")
IMG = BASE / "images"
OUT = BASE / "Диаграммы_Word"
OUT.mkdir(parents=True, exist_ok=True)

# копии приложений с диаграммами
for name in ["Приложение Б. Структура организации.docx",
             "Приложение Г. Функциональная диаграмма IDEF0.docx",
             "Приложение Д. Диаграмма классов.docx",
             "Приложение Е. Диаграмма прецедентов.docx",
             "Приложение Ж. Диаграмма взаимодействия.docx",
             "Приложение З. Схема базы данных.docx"]:
    source = BASE / name
    if source.exists():
        shutil.copy2(source, OUT / name)

# общий документ
doc = Document()
section = doc.sections[0]
section.left_margin, section.right_margin = Cm(2.5), Cm(1.5)
section.top_margin, section.bottom_margin = Cm(1.8), Cm(1.8)
style = doc.styles["Normal"]
style.font.name = "Times New Roman"
style.font.size = Pt(14)
style.paragraph_format.line_spacing = 1.5
style.paragraph_format.first_line_indent = Cm(1.25)
style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

footer = section.footer.paragraphs[0]
footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
run = footer.add_run()
field = OxmlElement("w:fldSimple")
field.set(qn("w:instr"), "PAGE")
run._r.addnext(field)

title = doc.add_paragraph()
title.alignment = WD_ALIGN_PARAGRAPH.CENTER
title.paragraph_format.first_line_indent = Cm(0)
r = title.add_run("ДИАГРАММЫ ПРИЛОЖЕНИЙ")
r.bold = True
r.font.size = Pt(18)

items = [
    ("org_v4.png", "Рисунок Б.1 – Организационная структура филиала"),
    ("idef0_context_v4.png", "Рисунок Г.1 – Контекстная диаграмма IDEF0 (A-0)"),
    ("idef0_decomp_v4.png", "Рисунок Г.2 – Декомпозиция процесса"),
    ("class_v4.png", "Рисунок Д.1 – Диаграмма классов"),
    ("usecase_v4.png", "Рисунок Е.1 – Диаграмма прецедентов"),
    ("sequence_v4.png", "Рисунок Ж.1 – Диаграмма взаимодействия"),
    ("er_core_v4.png", "Рисунок З.1 – Приёмка сырья и лабораторный контроль"),
    ("er_settlements_v4.png", "Рисунок З.2 – Взаиморасчёты, продукция и планы"),
    ("er_users_v4.png", "Рисунок З.3 – Пользователи, доступ и уведомления"),
]
for filename, caption in items:
    path = IMG / filename
    if not path.exists():
        print("нет файла:", path)
        continue
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.space_before = Pt(6)
    p.add_run().add_picture(str(path), width=Cm(16))
    c = doc.add_paragraph(caption)
    c.alignment = WD_ALIGN_PARAGRAPH.CENTER
    c.paragraph_format.first_line_indent = Cm(0)
    for run_ in c.runs:
        run_.font.size = Pt(12)
        run_.italic = True

path = OUT / "Все диаграммы (Word).docx"
doc.save(path)
print("готово:", path, round(path.stat().st_size / 1024), "КБ")
print("файлов в папке:", len(list(OUT.glob("*.docx"))))
