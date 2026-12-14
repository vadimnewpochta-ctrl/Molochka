# -*- coding: utf-8 -*-
"""drawio-файлы с точным изображением схем (без автопересечений)."""
import base64
from pathlib import Path

IMG = Path(r"C:\moloko\Документация\Приложения_Жабинский\images")
OUT = Path(r"C:\moloko\Документация\Приложения_Жабинский\drawio")
OUT.mkdir(parents=True, exist_ok=True)

files = {
    "Приложение_Б_Структура_организации.drawio": [("Оргструктура", "org_v4.png")],
    "Приложение_Г_Функциональная_диаграмма_IDEF0.drawio": [
        ("Контекстная A-0", "idef0_context_v4.png"),
        ("Декомпозиция A1–A7", "idef0_decomp_v4.png")],
    "Приложение_Д_Диаграмма_классов.drawio": [("Классы", "class_v5.png")],
    "Приложение_Е_Диаграмма_прецедентов.drawio": [("Прецеденты", "usecase_v5.png")],
    "Приложение_Ж_Диаграмма_взаимодействия.drawio": [("Последовательность", "sequence_v5.png")],
    "Приложение_З_Схема_базы_данных.drawio": [
        ("З.1 Приёмка и лаборатория", "er_core_v5.png"),
        ("З.2 Расчёты и продукция", "er_settlements_v5.png"),
        ("З.3 Пользователи и доступ", "er_users_v5.png")],
}

for filename, pages in files.items():
    body = []
    for page_name, png in pages:
        data = base64.b64encode((IMG / png).read_bytes()).decode()
        style = ("shape=image;verticalLabelPosition=bottom;verticalAlign=top;imageAspect=0;"
                 f"aspect=fixed;image=data:image/png,{data};")
        body.append(
            f'<diagram id="{page_name}" name="{page_name}">'
            '<mxGraphModel dx="1400" dy="900" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" '
            'arrows="1" fold="1" page="1" pageScale="1" pageWidth="1169" pageHeight="744" math="0" shadow="0">'
            '<root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            f'<mxCell id="img" value="" style="{style}" vertex="1" parent="1">'
            '<mxGeometry x="0" y="0" width="1169" height="744" as="geometry"/></mxCell>'
            '</root></mxGraphModel></diagram>')
    xml = ('<mxfile host="app.diagrams.net" modified="2026-12-14T12:00:00.000Z" agent="Moloko" '
           'version="24.0.0">' + "".join(body) + "</mxfile>")
    (OUT / filename).write_text(xml, encoding="utf-8")
    print(filename)
print("готово")
