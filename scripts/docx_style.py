"""Оформление приложений: Times New Roman 14, красная строка, ГОСТ-поля, таблицы, нумерация страниц."""
from __future__ import annotations

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

FONT = "Times New Roman"


def new_doc() -> Document:
    doc = Document()

    section = doc.sections[0]
    section.left_margin = Cm(3)
    section.right_margin = Cm(1.5)
    section.top_margin = Cm(2)
    section.bottom_margin = Cm(2)

    style = doc.styles["Normal"]
    style.font.name = FONT
    style.font.size = Pt(14)
    style._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    paragraph = style.paragraph_format
    paragraph.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    paragraph.first_line_indent = Cm(1.25)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    paragraph.space_after = Pt(0)
    paragraph.space_before = Pt(0)

    _page_numbers(doc)
    return doc


def _page_numbers(doc: Document) -> None:
    footer = doc.sections[0].footer
    paragraph = footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    fld.append(run)
    paragraph._p.append(fld)


def appendix_title(doc: Document, letter: str, title: str) -> None:
    """«ПРИЛОЖЕНИЕ А» — 16 pt капслоком по правому краю, название — по центру."""
    # 1-я строка: «ПРИЛОЖЕНИЕ А» — справа
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    paragraph.paragraph_format.first_line_indent = Cm(0)
    paragraph.paragraph_format.space_after = Pt(0)
    run = paragraph.add_run(f"ПРИЛОЖЕНИЕ {letter}")
    run.bold = True
    run.font.name = FONT
    run.font.size = Pt(16)

    # 2-я строка: название приложения — по центру
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.first_line_indent = Cm(0)
    paragraph.paragraph_format.space_after = Pt(0)
    run = paragraph.add_run(title.upper())
    run.bold = True
    run.font.name = FONT
    run.font.size = Pt(16)

    doc.add_paragraph().paragraph_format.space_after = Pt(6)


def heading(doc: Document, text: str, size: int = 14, indent: bool = True,
            space_before: int = 10, align=None) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.first_line_indent = Cm(1.25) if indent else Cm(0)
    paragraph.paragraph_format.space_before = Pt(space_before)
    paragraph.paragraph_format.space_after = Pt(4)
    paragraph.paragraph_format.keep_with_next = True
    if align is not None:
        paragraph.alignment = align
    run = paragraph.add_run(text)
    run.bold = True
    run.font.name = FONT
    run.font.size = Pt(size)


def columns_section(doc: Document, count: int = 2, space_cm: float = 0.7) -> None:
    """Новый непрерывный раздел с заданным числом колонок."""
    from docx.enum.section import WD_SECTION

    section = doc.add_section(WD_SECTION.CONTINUOUS)
    cols = section._sectPr.xpath("./w:cols")
    if cols:
        element = cols[0]
        element.set(qn("w:num"), str(count))
        element.set(qn("w:space"), str(int(space_cm * 567)))


def two_columns(doc: Document, count: int = 2, space_cm: float = 0.7) -> None:
    columns_section(doc, count, space_cm)


def one_column(doc: Document) -> None:
    columns_section(doc, 1)


def p(doc: Document, text: str, *, indent: bool = True, italic: bool = False,
      bold: bool = False, size: int = 14, align=WD_ALIGN_PARAGRAPH.JUSTIFY) -> None:
    paragraph = doc.add_paragraph()
    paragraph.alignment = align
    paragraph.paragraph_format.first_line_indent = Cm(1.25) if indent else Cm(0)
    paragraph.paragraph_format.space_after = Pt(2)
    run = paragraph.add_run(text)
    run.italic = italic
    run.bold = bold
    run.font.name = FONT
    run.font.size = Pt(size)


def bullets(doc: Document, items: list[str]) -> None:
    """Перечисление с маркером-тире (вместо точки)."""
    for item in items:
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        paragraph.paragraph_format.first_line_indent = Cm(1.25)
        paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
        paragraph.paragraph_format.space_after = Pt(0)
        run = paragraph.add_run(f"\u2013 {item}")
        run.font.name = FONT
        run.font.size = Pt(14)


def numbered(doc: Document, items: list[str]) -> None:
    for index, item in enumerate(items, start=1):
        paragraph = doc.add_paragraph()
        paragraph.paragraph_format.first_line_indent = Cm(1.25)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        run = paragraph.add_run(f"{index}. {item}")
        run.font.name = FONT
        run.font.size = Pt(14)


def table(doc: Document, headers: list[str], rows: list[list[str]],
          widths: list[float] | None = None, size: int = 12) -> None:
    table_obj = doc.add_table(rows=1, cols=len(headers))
    table_obj.style = "Table Grid"
    table_obj.alignment = WD_TABLE_ALIGNMENT.CENTER

    header_cells = table_obj.rows[0].cells
    for index, text in enumerate(headers):
        header_cells[index].text = ""
        paragraph = header_cells[index].paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.first_line_indent = Cm(0)
        run = paragraph.add_run(text)
        run.bold = True
        run.font.name = FONT
        run.font.size = Pt(size)

    for row in rows:
        cells = table_obj.add_row().cells
        for index, value in enumerate(row):
            cells[index].text = ""
            paragraph = cells[index].paragraphs[0]
            paragraph.paragraph_format.first_line_indent = Cm(0)
            paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
            run = paragraph.add_run(str(value))
            run.font.name = FONT
            run.font.size = Pt(size)

    if widths:
        for row in table_obj.rows:
            for index, width in enumerate(widths):
                row.cells[index].width = Cm(width)

    doc.add_paragraph().paragraph_format.space_after = Pt(4)


def image(doc: Document, path: str, width_cm: float = 16.0, caption: str | None = None) -> None:
    doc.add_picture(path, width=Cm(width_cm))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.paragraphs[-1].paragraph_format.first_line_indent = Cm(0)
    if caption:
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.first_line_indent = Cm(0)
        run = paragraph.add_run(caption)
        run.italic = True
        run.font.name = FONT
        run.font.size = Pt(12)


def code_block(doc: Document, text: str, size: int = 9) -> None:
    for line in text.rstrip("\n").splitlines():
        paragraph = doc.add_paragraph()
        paragraph.paragraph_format.first_line_indent = Cm(0)
        paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
        paragraph.paragraph_format.space_after = Pt(0)
        run = paragraph.add_run(line if line else " ")
        run.font.name = "Consolas"
        run.font.size = Pt(size)
        run._element.rPr.rFonts.set(qn("w:eastAsia"), "Consolas")


def page_break(doc: Document) -> None:
    doc.add_page_break()


def code_two_columns(doc: Document, text: str, size: int = 9) -> None:
    """Код в две колонки (таблица без рамок): левая половина строк и правая."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn as _qn

    lines = text.rstrip("\n").splitlines()
    half = (len(lines) + 1) // 2
    chunks = [lines[:half], lines[half:]]

    table = doc.add_table(rows=1, cols=2)
    table.autofit = False
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(_qn("w:val"), "nil")
        borders.append(element)
    tbl_pr.append(borders)

    for index, chunk in enumerate(chunks):
        cell = table.cell(0, index)
        cell.width = Cm(8.0)
        first = True
        for line in chunk:
            paragraph = cell.paragraphs[0] if first else cell.add_paragraph()
            first = False
            fmt = paragraph.paragraph_format
            fmt.first_line_indent = Cm(0)
            fmt.left_indent = Cm(0)
            fmt.space_before = Pt(0)
            fmt.space_after = Pt(0)
            fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
            run = paragraph.add_run(line if line else " ")
            run.font.name = "Consolas"
            run.font.size = Pt(size)
            run._element.rPr.rFonts.set(_qn("w:eastAsia"), "Consolas")

    doc.add_paragraph().paragraph_format.space_after = Pt(2)
