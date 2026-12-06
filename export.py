"""
Генерація друкованих версій календаря — PDF (ReportLab) та Word (python-docx).

Шрифт DejaVu Sans вбудовано у PDF (файли в static/fonts/), щоб кирилиця
друкувалась коректно на будь-якому комп'ютері незалежно від того, які
шрифти встановлені в системі. Для Word окремо вбудовувати шрифт не треба —
Word/LibreOffice самі підставляють системний шрифт (Calibri) з підтримкою
кирилиці.
"""
import os
from datetime import date as _date
from io import BytesIO
from collections import defaultdict

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer

from docx import Document
from docx.shared import Pt

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FONT_REGULAR = os.path.join(BASE_DIR, "static", "fonts", "DejaVuSans.ttf")
FONT_BOLD = os.path.join(BASE_DIR, "static", "fonts", "DejaVuSans-Bold.ttf")

WEEKDAYS_UA = ["Понеділок", "Вівторок", "Середа", "Четвер", "П'ятниця", "Субота", "Неділя"]
MONTHS_UA = ["Січень", "Лютий", "Березень", "Квітень", "Травень", "Червень",
             "Липень", "Серпень", "Вересень", "Жовтень", "Листопад", "Грудень"]

_fonts_registered = False


def _ensure_fonts():
    global _fonts_registered
    if _fonts_registered:
        return
    pdfmetrics.registerFont(TTFont("DejaVuSans", FONT_REGULAR))
    pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", FONT_BOLD))
    pdfmetrics.registerFontFamily("DejaVuSans", normal="DejaVuSans", bold="DejaVuSans-Bold")
    _fonts_registered = True


def _fmt_date(iso_date: str) -> str:
    y, m, d = map(int, iso_date.split("-"))
    dt = _date(y, m, d)
    return f"{WEEKDAYS_UA[dt.weekday()]}, {dt.day} {MONTHS_UA[dt.month - 1]} {dt.year}"


def _group_by_date(events):
    grouped = defaultdict(list)
    for e in events:
        grouped[e["date"]].append(e)
    for lst in grouped.values():
        lst.sort(key=lambda e: e.get("time") or "")
    return dict(sorted(grouped.items()))


def _esc(text):
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
def build_pdf(title: str, events: list) -> BytesIO:
    _ensure_fonts()
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        topMargin=18 * mm, bottomMargin=16 * mm, leftMargin=16 * mm, rightMargin=16 * mm,
        title=title,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("TitleUA", parent=styles["Title"], fontName="DejaVuSans-Bold",
                                  fontSize=18, spaceAfter=12)
    day_style = ParagraphStyle("DayUA", parent=styles["Heading2"], fontName="DejaVuSans-Bold",
                                fontSize=12, spaceBefore=14, spaceAfter=4,
                                textColor=colors.HexColor("#3B5BDB"))
    body_style = ParagraphStyle("BodyUA", parent=styles["Normal"], fontName="DejaVuSans",
                                 fontSize=10, leading=14)
    muted_style = ParagraphStyle("MutedUA", parent=body_style, fontSize=9,
                                  textColor=colors.HexColor("#777777"))
    empty_style = ParagraphStyle("EmptyUA", parent=body_style, textColor=colors.HexColor("#999999"))

    story = [Paragraph(_esc(title), title_style)]

    grouped = _group_by_date(events)
    if not grouped:
        story.append(Paragraph("На цей період планів немає.", empty_style))

    for date_iso, items in grouped.items():
        story.append(Paragraph(_esc(_fmt_date(date_iso)), day_style))
        for ev in items:
            line = (ev["time"] + "  " if ev.get("time") else "") + _esc(ev["title"])
            line = f"<b>{line}</b>"
            if ev.get("completed"):
                line = f"<strike>{line}</strike>"
            story.append(Paragraph(line, body_style))

            meta_bits = []
            if ev.get("person_name"):
                meta_bits.append("Людина: " + _esc(ev["person_name"]))
            if ev.get("tags"):
                meta_bits.append("Теги: " + _esc(ev["tags"]))
            if meta_bits:
                story.append(Paragraph(" &nbsp;·&nbsp; ".join(meta_bits), muted_style))

            if ev.get("description"):
                story.append(Paragraph(_esc(ev["description"]), body_style))

            for item in ev.get("checklist", []):
                mark = "\u2611" if item.get("checked") else "\u2610"
                story.append(Paragraph(f"{mark} {_esc(item['text'])}", muted_style))

            story.append(Spacer(1, 6))

    doc.build(story)
    buf.seek(0)
    return buf


# ---------------------------------------------------------------------------
# Word (.docx)
# ---------------------------------------------------------------------------
def build_docx(title: str, events: list) -> BytesIO:
    document = Document()
    style = document.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    document.add_heading(title, level=1)

    grouped = _group_by_date(events)
    if not grouped:
        document.add_paragraph("На цей період планів немає.")

    for date_iso, items in grouped.items():
        document.add_heading(_fmt_date(date_iso), level=2)
        for ev in items:
            p = document.add_paragraph()
            run = p.add_run((ev["time"] + "  " if ev.get("time") else "") + ev["title"])
            run.bold = True
            if ev.get("completed"):
                run.font.strike = True

            meta_bits = []
            if ev.get("person_name"):
                meta_bits.append("Людина: " + ev["person_name"])
            if ev.get("tags"):
                meta_bits.append("Теги: " + ev["tags"])
            if meta_bits:
                mp = document.add_paragraph(" · ".join(meta_bits))
                mp.runs[0].italic = True
                mp.runs[0].font.size = Pt(9)

            if ev.get("description"):
                document.add_paragraph(ev["description"])

            for item in ev.get("checklist", []):
                mark = "\u2611" if item.get("checked") else "\u2610"
                document.add_paragraph(f"{mark} {item['text']}", style="List Bullet")

    buf = BytesIO()
    document.save(buf)
    buf.seek(0)
    return buf
