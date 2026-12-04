"""Формирование «Приложение А. Информация о веб-приложении «Учёт поставок сырья»».

Запуск:
    python scripts/make_appendix_a.py
Результат:
    Документация/Приложение_А_Информация_о_сайте.docx
"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "Документация"
OUT_FILE = OUT_DIR / "Приложение_А_Информация_о_сайте.docx"

FONT = "Times New Roman"


# ---------- Вспомогательные функции ----------
def set_run_font(run, size: int = 12, bold: bool = False, italic: bool = False) -> None:
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = RGBColor(0, 0, 0)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), FONT)


def para(doc, text: str = "", *, size: int = 12, bold: bool = False, italic: bool = False,
         align=None, space_after: int = 4, first_line: float | None = None, style: str | None = None):
    p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(0)
    if first_line is not None:
        p.paragraph_format.first_line_indent = Cm(first_line)
    if text:
        run = p.add_run(text)
        set_run_font(run, size=size, bold=bold, italic=italic)
    return p


def heading(doc, text: str, level: int = 1) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10 if level == 1 else 6)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    run = p.add_run(text)
    set_run_font(run, size=13 if level == 1 else 12, bold=True)


def bullet(doc, text: str, size: int = 11) -> None:
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.left_indent = Cm(0.7)
    run = p.add_run(text)
    set_run_font(run, size=size)


def shade_cell(cell, color: str = "E8EEF7") -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    tc_pr.append(shd)


def make_table(doc, headers: list[str], rows: list[list[str]], widths: list[float] | None = None,
               size: int = 10):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True

    hdr = table.rows[0].cells
    for idx, title in enumerate(headers):
        hdr[idx].text = ""
        p = hdr[idx].paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(0)
        run = p.add_run(title)
        set_run_font(run, size=size, bold=True)
        shade_cell(hdr[idx])

    for row in rows:
        cells = table.add_row().cells
        for idx, value in enumerate(row):
            cells[idx].text = ""
            p = cells[idx].paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            run = p.add_run(str(value))
            set_run_font(run, size=size)

    if widths:
        for row in table.rows:
            for idx, width in enumerate(widths):
                row.cells[idx].width = Cm(width)

    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return table


def add_page_number(paragraph) -> None:
    run = paragraph.add_run()
    set_run_font(run, size=9)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_end)


# ---------- Документ ----------
def build() -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    doc = Document()

    # Базовый стиль
    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(12)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)

    # Параметры страницы A4
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(1.5)
    section.top_margin = Cm(2)
    section.bottom_margin = Cm(2)

    # Колонтитул с номером страницы
    footer_p = section.footer.paragraphs[0]
    footer_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    add_page_number(footer_p)

    # --- Шапка приложения ---
    para(doc, "Приложение А", size=14, bold=True, align=WD_ALIGN_PARAGRAPH.RIGHT, space_after=0)
    para(doc, "к акту сдачи-приёмки программного изделия", size=10, italic=True,
         align=WD_ALIGN_PARAGRAPH.RIGHT, space_after=14)

    para(doc, "Информация о веб-приложении", size=16, bold=True,
         align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    para(doc, "«Учёт поставок сырья»", size=16, bold=True,
         align=WD_ALIGN_PARAGRAPH.CENTER, space_after=10)
    para(doc, "Филиал «Сморгонские молочные продукты» ОАО «Лидский молочно-консервный комбинат»",
         size=11, italic=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=14)

    # --- 1. Общие сведения ---
    heading(doc, "1. Общие сведения")
    make_table(
        doc,
        ["Параметр", "Значение"],
        [
            ["Наименование", "Веб-приложение «Учёт поставок сырья»"],
            ["Заказчик", "Филиал «Сморгонские молочные продукты» ОАО «Лидский молочно-консервный комбинат», "
                         "236000, Гродненская обл., г. Сморгонь, ул. Я. Коласа, д. 78"],
            ["Назначение", "Оперативный учёт приёмки молока-сырья: регистрация партий, лабораторный контроль "
                           "и сортность, расчёт зачётного веса и стоимости, взаиморасчёты с поставщиками, "
                           "приёмные документы, прослеживаемость, отчётность"],
            ["Пользователи", "Приёмщик сырья, лаборант, экономист по сырью, бухгалтер, руководитель, администратор"],
            ["Версия", "1.0"],
            ["Режим эксплуатации", "Локальный запуск на рабочей станции или сервере предприятия; "
                                   "работа в браузере, обмен данными — JSON"],
        ],
        widths=[4.5, 12.0], size=10.5,
    )

    # --- 2. Технологическая платформа ---
    heading(doc, "2. Технологическая платформа")
    make_table(
        doc,
        ["Компонент", "Технология"],
        [
            ["Серверная часть", "Python 3.11+, FastAPI, ASGI-сервер Uvicorn"],
            ["Работа с данными", "SQLAlchemy 2.x (асинхронно), Pydantic v2"],
            ["База данных", "SQLite (локальный запуск по умолчанию); PostgreSQL — опционально, миграции Alembic"],
            ["Интерфейс", "Jinja2, Bootstrap 5, HTMX, адаптивная вёрстка"],
            ["Аутентификация", "JWT (HS256), cookie-сессия, Argon2id, RBAC (права в базе данных), CSRF-защита"],
            ["Документы и отчёты", "openpyxl (Excel), ReportLab (PDF), QR-коды партий"],
            ["Мониторинг", "Prometheus (`/metrics`), проверка состояния `/health`"],
            ["Тестирование", "pytest, httpx"],
        ],
        widths=[4.5, 12.0], size=10.5,
    )

    # --- 3. Доступ к системе ---
    heading(doc, "3. Адреса доступа")
    make_table(
        doc,
        ["Раздел", "Адрес"],
        [
            ["Веб-интерфейс", "http://127.0.0.1:8000/ui"],
            ["Документация API (Swagger)", "http://127.0.0.1:8000/docs"],
            ["Проверка работоспособности", "http://127.0.0.1:8000/health"],
            ["Метрики мониторинга", "http://127.0.0.1:8000/metrics"],
        ],
        widths=[6.0, 10.5], size=10.5,
    )

    # --- 4. Учётные записи и роли ---
    heading(doc, "4. Учётные записи и разграничение доступа")
    para(doc, "Разграничение прав реализовано по ролям; набор прав хранится в базе данных и может "
              "изменяться администратором в разделе «Пользователи → Матрица ролей».", size=11,
         first_line=1.0, space_after=6)
    make_table(
        doc,
        ["Роль", "Логин", "Пароль", "Основные возможности"],
        [
            ["Администратор", "admin", "admin123", "Все разделы, справочники, нормы, пользователи, права, аудит"],
            ["Приёмщик сырья", "receiver", "demo12345", "Регистрация партий, физический вес, акты приёмки, квитанции"],
            ["Лаборант", "lab", "demo12345", "Показатели качества, автоматическое определение сортности"],
            ["Экономист по сырью", "economist", "demo12345", "Поставщики, корректировка сорта, акты, взаиморасчёты, нормы"],
            ["Бухгалтер", "accountant", "demo12345", "Просмотр приёмок, квитанции, платежи, выгрузки"],
            ["Руководитель", "manager", "demo12345", "Просмотр поставок, отчёты, журнал аудита без редактирования"],
        ],
        widths=[3.6, 2.3, 2.3, 8.3], size=10,
    )
    para(doc, "Пароль администратора задаётся в файле конфигурации (.env) и подлежит смене при вводе "
              "в эксплуатацию.", size=9.5, italic=True, space_after=8)

    # --- 5. Реализованные функции ---
    heading(doc, "5. Реализованные функции")
    for text in [
        "приёмка: карточка прибытия молоковоза (поставщик, машина, номер партии, дата и время, "
        "заявленный и физический вес, водитель), статусы партии, скоростной ввод с клавиатуры, "
        "импорт весов со счётчиков, черновики приёмки;",
        "лабораторный контроль: жир, белок, плотность, кислотность, температура, группа чистоты, "
        "соматические клетки, КМАФАнМ, органолептика; автоматическое определение сорта "
        "(«экстра», «высший», «первый», «несортовое») по СТБ 1598-2006 с версионируемыми нормативами;",
        "ручная корректировка сортности с обязательным указанием причины и записью в журнал аудита;",
        "расчёт: зачётный вес на базисную жирность, жиро- и белкокилограммы, цена по сорту, доплаты "
        "(за белок, охлаждение, доставку, сбор от населения), итоговая стоимость с детализацией;",
        "приёмные документы: акт приёмки и приёмная квитанция с выгрузкой в PDF и Excel, "
        "акты расхождений по качеству и количеству;",
        "взаиморасчёты: начислено, выплачено, задолженность по каждому поставщику, сверка за период "
        "с выгрузкой в Excel;",
        "прослеживаемость: уникальный номер и QR-код партии, связь «партия сырья → партия продукции», "
        "отчёт о прослеживаемости;",
        "отчётность: реестр приёмок, качество молока, взаиморасчёты, сводка по поставкам, "
        "акты расхождений, прослеживаемость — с фильтрами по датам, поставщику, сорту и району, "
        "выгрузкой в JSON, Excel и PDF; экспорт для ветеринарного контроля (CSV, XML);",
        "интеграции: журнал обмена с 1С, счётчиками молока, лабораторным оборудованием и складским "
        "контуром, повторная отправка, идемпотентность; до подключения внешних систем обмен "
        "фиксируется в журнале со статусом «пропущено»;",
        "безопасность и учёт: роли и права, хеширование паролей, защита форм, журнал аудита "
        "с запретом изменения и удаления записей.",
    ]:
        bullet(doc, text, size=10.5)

    # --- 6. Структура проекта ---
    heading(doc, "6. Состав программного комплекса")
    make_table(
        doc,
        ["Каталог / файл", "Назначение"],
        [
            ["app/main.py", "Точка входа приложения, маршруты, защита, метрики"],
            ["app/models/", "Модели данных (13 таблиц): поставщики, партии, качество, приёмки, "
                            "квитанции, расхождения, взаиморасчёты, аудит, интеграции, пользователи, продукция"],
            ["app/routers/", "Маршруты API и веб-интерфейса"],
            ["app/services/", "Расчёты, сортность, оформление документов, справочники"],
            ["app/integrations/", "Адаптеры обмена: 1С, счётчики, лаборатория, склад"],
            ["app/reports/", "Формирование отчётов (Excel, PDF, CSV, XML), QR-коды"],
            ["app/templates/, app/static/", "Шаблоны страниц и оформление интерфейса"],
            ["alembic/", "Миграции базы данных (для PostgreSQL)"],
            ["tests/", "Автоматические тесты"],
            ["init_db.sql", "Создание базы и пользователя PostgreSQL"],
            [".env.example", "Образец файла конфигурации"],
            ["README.md", "Инструкция по запуску и эксплуатации"],
        ],
        widths=[5.0, 11.5], size=10,
    )

    # --- 7. Порядок запуска ---
    heading(doc, "7. Порядок запуска")
    steps = [
        "Установить Python 3.11 или новее.",
        "В каталоге проекта создать виртуальное окружение: python -m venv .venv",
        "Активировать окружение: .venv\\Scripts\\activate (Windows) или source .venv/bin/activate (Linux).",
        "Установить зависимости: pip install -r requirements.txt",
        "Скопировать .env.example в .env и при необходимости указать параметры подключения и интеграций.",
        "Запустить приложение: uvicorn app.main:app --reload",
        "Открыть в браузере http://127.0.0.1:8000/ui и войти под учётной записью администратора.",
    ]
    for idx, text in enumerate(steps, start=1):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.left_indent = Cm(0.8)
        p.paragraph_format.first_line_indent = Cm(-0.5)
        run = p.add_run(f"{idx}. {text}")
        set_run_font(run, size=10.5)

    para(doc, "При первом запуске база данных и справочники (нормативы СТБ 1598-2006, матрица прав, "
              "учётные записи, демонстрационные данные) создаются автоматически — установка сервера "
              "базы данных не требуется.", size=10, italic=True, space_after=10)

    # --- 8. Примечание об интеграциях ---
    heading(doc, "8. Примечание о внешних интеграциях")
    para(doc, "Обмен данными с подсистемой «ЮИ:Молокозавод» — «Заготовка молока» (1С), электронными "
              "счётчиками молока, лабораторным оборудованием и складским контуром реализован "
              "программно: предусмотрены журнал обмена, повторная отправка и идемпотентность. "
              "Фактическое включение обмена выполняется после получения адресов сервисов, токенов "
              "доступа и согласования формата JSON-сообщений с ответственными за указанные системы. "
              "До подключения операции обмена регистрируются в журнале интеграции без потери "
              "введённых данных.", size=11, first_line=1.0, space_after=12)

    # --- Подписи ---
    para(doc, "", space_after=6)
    make_table(
        doc,
        ["Исполнитель", "Заказчик"],
        [
            ["\n\n____________________ / ______________ /\n\n«____» ______________ 20____ г.",
             "\n\n____________________ / ______________ /\n\n«____» ______________ 20____ г."],
        ],
        widths=[8.2, 8.2], size=10.5,
    )

    doc.save(OUT_FILE)
    return OUT_FILE


if __name__ == "__main__":
    path = build()
    print(f"Создан файл: {path}")
