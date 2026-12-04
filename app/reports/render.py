"""Рендеринг отчётов: JSON, Excel (openpyxl), PDF (reportlab), CSV, XML.

Единая модель отчёта: ReportData (заголовок, колонки, строки, итоги) → нужный формат.
"""
from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.audit import to_jsonable
from app.config import settings

# Форматы Excel по типу колонки
KIND_FORMATS = {
    "weight": "#,##0.000",
    "money": "#,##0.00",
    "price": "#,##0.0000",
    "percent": "0.00",
    "int": "#,##0",
}


@dataclass
class Column:
    key: str
    label: str
    kind: str = "text"  # text | int | weight | money | price | percent | datetime | date


@dataclass
class ReportData:
    key: str
    title: str
    columns: list[Column]
    rows: list[dict[str, Any]]
    totals: dict[str, Any] | None = None
    period: str = ""  # текстовое описание периода/фильтров
    orientation: str = "landscape"
    meta: dict[str, Any] = field(default_factory=dict)

    def header(self) -> list[str]:
        return [c.label for c in self.columns]

    def row_values(self, row: dict[str, Any]) -> list[Any]:
        return [to_jsonable(row.get(c.key)) for c in self.columns]


# ---------- Общие утилиты ----------
def fmt_date(value: date | datetime | None) -> str:
    if value is None:
        return ""
    return value.strftime("%d.%m.%Y")


def fmt_datetime(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.astimezone(settings.tz).strftime("%d.%m.%Y %H:%M")


def fmt_num(value: Any, digits: int = 2) -> str:
    if value is None:
        return ""
    return f"{float(value):,.{digits}f}".replace(",", " ").replace(".", ",")


def period_text(filters) -> str:
    """Строка периода по фильтрам отчёта (для шапок документов)."""
    parts: list[str] = []
    if getattr(filters, "period", None):
        parts.append(f"Период: {filters.period}")
    elif getattr(filters, "date_from", None) or getattr(filters, "date_to", None):
        parts.append(f"Период: с {fmt_date(filters.date_from) or '…'} по {fmt_date(filters.date_to) or '…'}")
    if getattr(filters, "supplier_id", None):
        parts.append(f"Поставщик: № {filters.supplier_id}")
    if getattr(filters, "grade", None):
        parts.append(f"Сорт: {filters.grade}")
    if getattr(filters, "region", None):
        parts.append(f"Район: {filters.region}")
    return "; ".join(parts)


def generated_at_text() -> str:
    return datetime.now(settings.tz).strftime("%d.%m.%Y %H:%M")


# ---------- JSON ----------
def report_json(data: ReportData) -> dict[str, Any]:
    return {
        "report": data.key,
        "title": data.title,
        "enterprise": settings.enterprise_name,
        "period": data.period,
        "generated_at": datetime.now(settings.tz).isoformat(),
        "columns": [{"key": c.key, "label": c.label, "kind": c.kind} for c in data.columns],
        "rows": [dict(zip([c.key for c in data.columns], data.row_values(r))) for r in data.rows],
        "totals": to_jsonable(data.totals),
        **({"meta": to_jsonable(data.meta)} if data.meta else {}),
    }


# ---------- Excel ----------
def _excel_cell_value(value: Any, kind: str) -> Any:
    if value is None:
        return None
    if kind in KIND_FORMATS:
        return float(value) if kind != "int" else int(value)
    if isinstance(value, datetime):
        return value.astimezone(settings.tz).replace(tzinfo=None)
    return value


def render_excel(data: ReportData) -> bytes:
    """Книга Excel: шапка предприятия, заголовок, период, таблица с фильтром и итогами."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Отчёт"
    ws.sheet_view.showGridLines = False
    bold = Font(bold=True)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(len(data.columns), 2))
    ws.cell(row=1, column=1, value=settings.enterprise_name).font = Font(bold=True, size=14)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(len(data.columns), 2))
    ws.cell(row=2, column=1, value=settings.enterprise_address).font = Font(size=9, italic=True)
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=max(len(data.columns), 2))
    ws.cell(row=3, column=1, value=data.title).font = Font(bold=True, size=12)
    if data.period:
        ws.merge_cells(start_row=4, start_column=1, end_row=4, end_column=max(len(data.columns), 2))
        ws.cell(row=4, column=1, value=data.period).font = Font(size=10)
    header_row = 5
    header_fill = PatternFill("solid", fgColor="DDEBF7")
    thin = Side(style="thin", color="999999")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for idx, col in enumerate(data.columns, start=1):
        cell = ws.cell(row=header_row, column=idx, value=col.label)
        cell.font = bold
        cell.fill = header_fill
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        cell.border = border
    ws.row_dimensions[header_row].height = 32
    row_idx = header_row
    for row in data.rows:
        row_idx += 1
        for idx, col in enumerate(data.columns, start=1):
            cell = ws.cell(row=row_idx, column=idx, value=_excel_cell_value(row.get(col.key), col.kind))
            cell.border = border
            if col.kind in KIND_FORMATS:
                cell.number_format = KIND_FORMATS[col.kind]
                cell.alignment = Alignment(horizontal="right")
            elif isinstance(row.get(col.key), datetime):
                cell.number_format = "DD.MM.YYYY HH:MM"
            elif isinstance(row.get(col.key), date):
                cell.number_format = "DD.MM.YYYY"
    last_data_row = row_idx
    if data.totals:
        row_idx += 1
        for idx, col in enumerate(data.columns, start=1):
            value = data.totals.get(col.key)
            cell = ws.cell(row=row_idx, column=idx, value=_excel_cell_value(value, col.kind) if value is not None else None)
            cell.font = bold
            cell.border = border
            if col.kind in KIND_FORMATS and value is not None:
                cell.number_format = KIND_FORMATS[col.kind]
                cell.alignment = Alignment(horizontal="right")
        ws.cell(row=row_idx, column=1, value=data.totals.get("label") or "Итого").font = bold
    # Ширины колонок — по максимальной длине текста
    for idx, col in enumerate(data.columns, start=1):
        lengths = [len(str(col.label))]
        for row in data.rows[:500]:
            value = row.get(col.key)
            if value is not None:
                lengths.append(len(fmt_num(value, 3) if col.kind in KIND_FORMATS else str(value)))
        ws.column_dimensions[get_column_letter(idx)].width = max(10, min(max(lengths) + 2, 60))
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(data.columns))}{last_data_row}"
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ---------- PDF ----------
_FONTS: dict[str, str | None] = {"regular": None, "bold": None, "italic": None}


def _font_candidates() -> list[tuple[str, str, str]]:
    """Кандидаты (regular, bold, italic): настройка → Windows (Arial) → Linux (DejaVu/Liberation) → встроенный reportlab."""
    import reportlab

    bundled = Path(reportlab.__file__).resolve().parent / "fonts"
    windows = Path(r"C:\Windows\Fonts")
    candidates: list[tuple[str, str, str]] = []
    if settings.pdf_font_path:
        p = Path(settings.pdf_font_path)
        candidates.append((str(p), str(p.with_name(p.stem + "-Bold" + p.suffix)), str(p.with_name(p.stem + "-Oblique" + p.suffix))))
    candidates += [
        (str(windows / "arial.ttf"), str(windows / "arialbd.ttf"), str(windows / "ariali.ttf")),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf"),
        (str(bundled / "DejaVuSans.ttf"), str(bundled / "DejaVuSans-Bold.ttf"), str(bundled / "DejaVuSans-Oblique.ttf")),
    ]
    return [c for c in candidates if Path(c[0]).exists()]


def register_pdf_fonts() -> tuple[str, str, str]:
    """Регистрирует шрифт с кириллицей; возвращает имена (regular, bold, italic)."""
    if _FONTS["regular"]:
        return _FONTS["regular"], _FONTS["bold"], _FONTS["italic"]  # type: ignore[return-value]
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    regular = bold = italic = None
    for regular_path, bold_path, italic_path in _font_candidates():
        try:
            pdfmetrics.registerFont(TTFont("MilkSans", regular_path))
            regular = "MilkSans"
            if Path(bold_path).exists():
                pdfmetrics.registerFont(TTFont("MilkSans-Bold", bold_path))
                bold = "MilkSans-Bold"
            if Path(italic_path).exists():
                pdfmetrics.registerFont(TTFont("MilkSans-Italic", italic_path))
                italic = "MilkSans-Italic"
            break
        except Exception:  # повреждённый шрифт → следующий кандидат
            continue
    if regular is None:
        regular, bold, italic = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"
    _FONTS.update({"regular": regular, "bold": bold or regular, "italic": italic or regular})
    return regular, bold or regular, italic or regular


def render_pdf(data: ReportData, *, signatures: list[str] | None = None, intro_lines: list[str] | None = None) -> bytes:
    """PDF с таблицей отчёта (A4, альбомная/книжная ориентация, повтор шапки на каждой странице)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    regular, bold, italic = register_pdf_fonts()
    page_size = landscape(A4) if data.orientation == "landscape" else A4
    margin = 12 * mm
    base = ParagraphStyle("base", fontName=regular, fontSize=7.5, leading=9)
    base_center = ParagraphStyle("center", parent=base, alignment=1)
    base_right = ParagraphStyle("right", parent=base, alignment=2)
    title_style = ParagraphStyle("title", fontName=bold, fontSize=13, leading=16, spaceAfter=2)
    sub_style = ParagraphStyle("sub", fontName=regular, fontSize=9, leading=11)
    small_italic = ParagraphStyle("small", fontName=italic, fontSize=7.5, leading=9, textColor=colors.grey)
    header_style = ParagraphStyle("header", fontName=bold, fontSize=7.5, leading=9, alignment=1)

    def cell(value: Any, kind: str, style: ParagraphStyle) -> Paragraph:
        if value is None:
            return Paragraph("", style)
        if kind in KIND_FORMATS:
            digits = {"weight": 3, "money": 2, "price": 4, "percent": 2, "int": 0}[kind]
            return Paragraph(escape(fmt_num(value, digits)), base_right)
        if kind == "date" or isinstance(value, date):
            if isinstance(value, str) and kind == "date":
                value = date.fromisoformat(value[:10])
            return Paragraph(escape(fmt_date(value)), base_center)
        if isinstance(value, datetime):
            return Paragraph(escape(fmt_datetime(value)), base_center)
        return Paragraph(escape(str(value)), style)

    story: list[Any] = [
        Paragraph(escape(settings.enterprise_name), title_style),
        Paragraph(escape(settings.enterprise_address), small_italic),
        Spacer(1, 4 * mm),
        Paragraph(escape(data.title), ParagraphStyle("h2", fontName=bold, fontSize=11, leading=13, spaceAfter=2)),
    ]
    if data.period:
        story.append(Paragraph(escape(data.period), sub_style))
    for line in intro_lines or []:
        story.append(Paragraph(escape(line), sub_style))
    story.append(Spacer(1, 3 * mm))

    # Ширины колонок — пропорционально «весу» содержимого, строго в пределах полосы набора
    width_total = page_size[0] - 2 * margin
    weights: list[float] = []
    for col in data.columns:
        sample = [len(str(col.label))] + [len(str(r.get(col.key))) if r.get(col.key) is not None else 0 for r in data.rows[:300]]
        if col.kind in KIND_FORMATS:
            weights.append(max(7.0, min(float(max(sample)), 14.0)))
        else:
            weights.append(max(7.0, min(float(max(sample)) * 0.9, 40.0)))
    weight_sum = sum(weights) or 1.0
    # Пропорциональное распределение: сумма ширин всегда равна доступной ширине.
    col_widths = [width_total * w / weight_sum for w in weights]
    # Минимальная ширина колонки, чтобы текст не «схлопывался», затем масштабируем обратно.
    min_width = 9 * mm
    col_widths = [max(min_width, w) for w in col_widths]
    total_now = sum(col_widths)
    if total_now > width_total:
        factor = width_total / total_now
        col_widths = [w * factor for w in col_widths]

    # Для широких таблиц уменьшаем шрифт, чтобы данные читались.
    many_columns = len(data.columns) > 11
    if many_columns:
        base.fontSize, base.leading = 6.2, 7.4
        header_style.fontSize, header_style.leading = 6.2, 7.4

    table_rows = [[Paragraph(escape(c.label), header_style) for c in data.columns]]
    table_rows += [[cell(r.get(c.key), c.kind, base) for c in data.columns] for r in data.rows]
    if data.totals:
        table_rows.append([
            Paragraph(escape(str(data.totals.get("label") or "Итого")), header_style) if i == 0 else cell(data.totals.get(c.key), c.kind, base)
            for i, c in enumerate(data.columns)
        ])
    table = Table(table_rows, colWidths=col_widths, repeatRows=1)
    style_commands = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDEBF7")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#7F7F7F")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
    ]
    if data.totals:
        last = len(table_rows) - 1
        style_commands += [("BACKGROUND", (0, last), (-1, last), colors.HexColor("#F2F2F2")),
                           ("LINEABOVE", (0, last), (-1, last), 0.8, colors.black)]
    table.setStyle(TableStyle(style_commands))
    story.append(table)
    if signatures:
        story.append(Spacer(1, 8 * mm))
        for sig in signatures:
            story.append(Paragraph(escape(sig), sub_style))
            story.append(Spacer(1, 2 * mm))

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont(regular, 7)
        canvas.setFillColor(colors.grey)
        canvas.drawString(margin, 8 * mm, f"Сформировано: {generated_at_text()}  •  {settings.app_name}")
        canvas.drawRightString(page_size[0] - margin, 8 * mm, f"Стр. {doc.page}")
        canvas.restoreState()

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=page_size, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=16 * mm,
                            title=data.title, author=settings.enterprise_name)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buffer.getvalue()


def render_document_pdf(title: str, lines: list[str], table_rows: list[list[str]] | None = None, *, wide: bool = False,
                        signatures: list[str] | None = None) -> bytes:
    """Простой текстовый документ (акт, квитанция): заголовок, строки, таблица, подписи."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    regular, bold, italic = register_pdf_fonts()
    page_size = landscape(A4) if wide else A4
    margin = 15 * mm
    base = ParagraphStyle("base", fontName=regular, fontSize=9, leading=12)
    text_rows = [[Paragraph(escape(str(c)), base) for c in row] for row in (table_rows or [])]
    width_total = page_size[0] - 2 * margin
    n = max(len(r) for r in text_rows) if text_rows else 1
    table: Table | None = None
    if text_rows:
        table = Table(text_rows, colWidths=[width_total / n] * n, repeatRows=1)
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#7F7F7F")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDEBF7")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
    story: list[Any] = [Paragraph(escape(settings.enterprise_name), ParagraphStyle("o", fontName=bold, fontSize=12, leading=15, alignment=1)),
                        Paragraph(escape(settings.enterprise_address), ParagraphStyle("oa", fontName=regular, fontSize=8, leading=10, alignment=1,
                                                                                       textColor=colors.grey)),
                        Spacer(1, 6 * mm),
                        Paragraph(escape(title), ParagraphStyle("t", fontName=bold, fontSize=12, leading=15, alignment=1, spaceAfter=4 * mm))]
    for line in lines:
        story.append(Paragraph(escape(line), base))
        story.append(Spacer(1, 1.5 * mm))
    if table is not None:
        story.append(Spacer(1, 3 * mm))
        story.append(table)
    if signatures:
        story.append(Spacer(1, 12 * mm))
        for sig in signatures:
            story.append(Paragraph(escape(sig), base))
            story.append(Spacer(1, 3 * mm))
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=page_size, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=15 * mm,
                           title=title, author=settings.enterprise_name)
    doc.build(story)
    return buffer.getvalue()


# ---------- CSV / XML ----------
def format_value(value: Any, kind: str = "text") -> str:
    """Человекочитаемое значение ячейки (даты ДД.ММ.ГГГГ, числа с запятой) для CSV/XML."""
    if value is None:
        return ""
    if kind in KIND_FORMATS:
        digits = {"weight": 3, "money": 2, "price": 4, "percent": 2, "int": 0}[kind]
        return fmt_num(value, digits)
    if isinstance(value, datetime):
        return fmt_datetime(value)
    if isinstance(value, date):
        return fmt_date(value)
    return str(value)


def render_csv(columns: list[Column], rows: list[dict[str, Any]]) -> bytes:
    """CSV для Excel (разделитель «;», UTF-8 с BOM)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow([c.label for c in columns])
    for row in rows:
        writer.writerow([format_value(row.get(c.key), c.kind) for c in columns])
    return buffer.getvalue().encode("utf-8-sig")


def render_xml(root_name: str, row_name: str, columns: list[Column], rows: list[dict[str, Any]], *, attributes: dict[str, str] | None = None) -> bytes:
    root = ET.Element(root_name, attributes or {})
    for row in rows:
        node = ET.SubElement(root, row_name)
        for col in columns:
            value = row.get(col.key)
            child = ET.SubElement(node, col.key)
            child.text = "" if value is None else str(to_jsonable(value))
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


__all__ = [
    "Column",
    "ReportData",
    "render_excel",
    "render_pdf",
    "render_document_pdf",
    "render_csv",
    "render_xml",
    "report_json",
    "register_pdf_fonts",
    "fmt_date",
    "fmt_datetime",
    "fmt_num",
    "format_value",
    "period_text",
    "generated_at_text",
]
