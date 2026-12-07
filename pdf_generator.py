from io import BytesIO
import os
import re

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import (
    getSampleStyleSheet,
    ParagraphStyle
)
from reportlab.lib.enums import (
    TA_CENTER,
    TA_RIGHT,
    TA_LEFT
)
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    KeepTogether
)
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

import arabic_reshaper
from bidi.algorithm import get_display


# ------------------------------------------------
# Urdu Font
# ------------------------------------------------

BASE_DIR = os.path.dirname(
    os.path.abspath(__file__)
)

URDU_FONT_PATH = os.path.join(
    BASE_DIR,
    "fonts",
    "NotoNaskhArabic-Regular.ttf"
)


# Register Urdu font
pdfmetrics.registerFont(
    TTFont(
        "NotoNaskhArabic",
        URDU_FONT_PATH
    )
)


# ------------------------------------------------
# Detect Urdu
# ------------------------------------------------

def contains_urdu(text):

    return any(
        "\u0600" <= character <= "\u06FF"
        for character in text
    )


# ------------------------------------------------
# Prepare Urdu text
# ------------------------------------------------

def prepare_urdu_text(text):

    reshaped = arabic_reshaper.reshape(
        text
    )

    return get_display(
        reshaped
    )


# ------------------------------------------------
# Round 118: sanitize text for the PDF fonts
# ------------------------------------------------
# The PDF renders English with ReportLab's built-in Helvetica /
# Helvetica-Bold, which only covers WinAnsi (cp1252). Characters
# outside WinAnsi — subscript digits (₂ U+2082), the arrow (→
# U+2192), the non-breaking hyphen (U+2011), check marks, stars —
# have no glyph and come out as black boxes (tofu) in the PDF.
# The AI still writes CO₂, H₂O, "->" arrows and "Light-dependent"
# with a non-breaking hyphen, so the generator must normalize the
# text itself instead of asking the AI to stop writing them.
#
# Subscript/superscript digits become real <sub>/<sup> markup so
# CO₂ renders as CO with a proper subscript 2. Other unsafe symbols
# become plain ASCII equivalents. Anything still outside cp1252 after
# those maps is replaced with "?" rather than a black box.

_SUBSCRIPT_DIGITS = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
    "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
}

_SUPERSCRIPT_DIGITS = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "-",
}

# Characters WinAnsi lacks, mapped to ASCII. Characters WinAnsi DOES
# have are deliberately left alone: ± × ° – — ‘’ “” • … ™ © ® ½ μ.
_CHAR_REPLACEMENTS = {
    "→": "->", "←": "<-", "↑": "^", "↓": "v", "↔": "<->",
    "⇒": "=>", "⇐": "<=", "⇔": "<=>",
    "−": "-",  # minus sign U+2212
    "‐": "-", "‑": "-",  # hyphen U+2010, non-breaking hyphen U+2011
    "­": "",  # soft hyphen U+00AD
    "​": "", "‌": "", "‍": "",  # zero-width space / joiners
    "✓": "[x]", "✔": "[x]", "☑": "[x]",
    "★": "*", "☆": "*",
    "●": "-", "○": "o", "◆": "-", "■": "-", "□": "-",
    "≤": "<=", "≥": ">=", "≠": "!=", "≈": "~",
    "∞": "infinity",
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta",
    "ε": "epsilon", "λ": "lambda", "π": "pi", "σ": "sigma",
    "φ": "phi", "ω": "omega", "Δ": "Delta", "Ω": "Ohm",
    "θ": "theta",
}


def _replace_unsafe_chars(text):
    """Replace WinAnsi-unsafe chars, preserving <sub>/<sup>/<b> tags."""
    for source, target in _CHAR_REPLACEMENTS.items():
        text = text.replace(source, target)
    out = []
    in_tag = False
    for char in text:
        if char == "<":
            in_tag = True
            out.append(char)
            continue
        if char == ">":
            in_tag = False
            out.append(char)
            continue
        if in_tag:
            out.append(char)
            continue
        try:
            char.encode("cp1252")
        except UnicodeEncodeError:
            out.append("?")
        else:
            out.append(char)
    return "".join(out)


_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_MD_BOLD_US_RE = re.compile(r"__(.+?)__")
_MD_CODE_RE = re.compile(r"`([^`]*)`")
_MD_ATX_RE = re.compile(r"^#{1,6}\s+(.*)$")
_MD_WHOLE_BOLD_RE = re.compile(r"^\*\*(.+?)\*\*\s*$")
_MD_WHOLE_BOLD_US_RE = re.compile(r"^__(.+?)__\s*$")


def clean_markdown_line(line):
    """Strip Markdown heading markers from one line.

    Returns (text, markdown_heading). A line wrapped in **...** or
    starting with "# " is the author's heading signal, so it is
    reported as a heading even when it looks like a numbered item
    ("**3. Contact Information**"). Inline `code` backticks are
    removed; inline **bold** is left for sanitize_paragraph_text
    to turn into <b>.
    """
    text = line.strip()
    markdown_heading = False

    atx = _MD_ATX_RE.match(text)
    if atx:
        text = atx.group(1).strip()
        markdown_heading = True

    whole_bold = (
        _MD_WHOLE_BOLD_RE.match(text)
        or _MD_WHOLE_BOLD_US_RE.match(text)
    )
    if whole_bold:
        text = whole_bold.group(1).strip()
        markdown_heading = True

    text = _MD_CODE_RE.sub(r"\1", text)
    return text, markdown_heading


def sanitize_paragraph_text(text):
    """Escape HTML, convert sub/superscripts to tags, bold to <b>,
    and replace WinAnsi-unsafe characters. Input is plain text
    (Markdown heading markers already stripped); output is a
    ReportLab Paragraph fragment."""
    text = (
        text
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    for source, digit in _SUBSCRIPT_DIGITS.items():
        text = text.replace(source, "<sub>%s</sub>" % digit)
    for source, digit in _SUPERSCRIPT_DIGITS.items():
        text = text.replace(source, "<sup>%s</sup>" % digit)
    text = _MD_BOLD_RE.sub(r"<b>\1</b>", text)
    text = _MD_BOLD_US_RE.sub(r"<b>\1</b>", text)
    return _replace_unsafe_chars(text)


def sanitize_plain_text(text):
    """Same normalization as sanitize_paragraph_text but without
    any markup — for Urdu text (reshaping would mangle tags) and
    for the title. Subscripts become plain digits."""
    for source, digit in _SUBSCRIPT_DIGITS.items():
        text = text.replace(source, digit)
    for source, digit in _SUPERSCRIPT_DIGITS.items():
        text = text.replace(source, digit)
    for source, target in _CHAR_REPLACEMENTS.items():
        text = text.replace(source, target)
    out = []
    for char in text:
        try:
            char.encode("cp1252")
        except UnicodeEncodeError:
            # Urdu / Arabic letters are fine for the Noto font;
            # only drop characters neither font can render.
            if "\u0600" <= char <= "\u06FF" or "\u0750" <= char <= "\u077F":
                out.append(char)
            else:
                out.append("?")
        else:
            out.append(char)
    return "".join(out)


# ------------------------------------------------
# Markdown tables
# ------------------------------------------------

def parse_table_row(line):
    """Return the list of cells for a "| a | b |" line, else None."""
    text = line.strip()
    if not text.startswith("|"):
        return None
    cells = [cell.strip() for cell in text.strip("|").split("|")]
    if len(cells) < 2:
        return None
    return cells


def is_table_separator_row(cells):
    return all(
        re.match(r"^:?-{2,}:?$", cell)
        for cell in cells
    )


def build_table(rows, header_style, cell_style):
    """Render parsed Markdown table rows as a ReportLab Table.
    rows[0] is the header row; the "|---|---|" separator row must
    already have been dropped by the caller."""
    data = []
    for row_index, row in enumerate(rows):
        style = header_style if row_index == 0 else cell_style
        data.append([
            Paragraph(
                sanitize_paragraph_text(cell) or " ",
                style
            )
            for cell in row
        ])
    column_count = max(len(row) for row in rows)
    available_width = A4[0] - 36 * mm
    table = Table(
        data,
        colWidths=[available_width / column_count] * column_count,
        repeatRows=1,
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e1b4b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return table


# ------------------------------------------------
# Detect headings
# ------------------------------------------------
# Same rule as the frontend result renderer (App.jsx
# renderResultLines): the model is told to use clear headings but
# forbidden Markdown symbols, so a heading arrives as a plain short
# line — short, no sentence-ending punctuation, not a bullet or
# numbered item, and followed by more content.
#
# Round 118: heading detection now runs on the Markdown-cleaned
# text. A line the author wrapped in **...** (or "# ") is a heading
# even if it starts with a number ("**3. Contact Information**");
# a plain numbered list item ("1. Light-dependent reactions")
# stays body text.

_HEADING_END_PUNCT = (".", "!", "?", "۔", "؟")


def is_heading_line(line, has_following_content, markdown_heading=False):

    text = line.strip()

    if not text or not has_following_content:
        return False

    # MCQ options ("A) ...", "B. ...") are never headings, even when the
    # model wraps them in **...**.
    if re.match(r"^[A-Za-z][.)]\s", text):
        return False

    if markdown_heading:
        if text.endswith(_HEADING_END_PUNCT):
            return False
        if len(text) > 60:
            return False
        if len(text.split()) > 7:
            return False
        return True

    if text[0] in ("•", "-", "*"):
        return False

    if re.match(r"^\d+[.)]", text):
        return False

    if text.endswith(_HEADING_END_PUNCT):
        return False

    if len(text) > 60:
        return False

    if len(text.split()) > 7:
        return False

    return True


# ------------------------------------------------
# Generate PDF
# ------------------------------------------------

def generate_pdf(
    title,
    content
):

    buffer = BytesIO()


    # ------------------------------------------------
    # PDF document
    # ------------------------------------------------

    document = SimpleDocTemplate(

        buffer,

        pagesize=A4,

        rightMargin=18 * mm,

        leftMargin=18 * mm,

        topMargin=18 * mm,

        bottomMargin=18 * mm
    )


    # ------------------------------------------------
    # Styles
    # ------------------------------------------------

    styles = getSampleStyleSheet()


    # English title
    title_style = ParagraphStyle(

        "CustomTitle",

        parent=styles["Title"],

        alignment=TA_CENTER,

        spaceAfter=20
    )


    # English body
    body_style = ParagraphStyle(

        "CustomBody",

        parent=styles["BodyText"],

        fontName="Helvetica",

        fontSize=10.5,

        leading=16,

        spaceAfter=10,

        alignment=TA_LEFT
    )


    # Urdu title
    urdu_title_style = ParagraphStyle(

        "UrduTitle",

        parent=styles["Title"],

        fontName="NotoNaskhArabic",

        fontSize=20,

        leading=28,

        alignment=TA_RIGHT,

        spaceAfter=20
    )


    # Urdu body
    urdu_body_style = ParagraphStyle(

        "UrduBody",

        parent=styles["BodyText"],

        fontName="NotoNaskhArabic",

        fontSize=12,

        leading=20,

        spaceAfter=10,

        alignment=TA_RIGHT
    )


    # English heading
    heading_style = ParagraphStyle(

        "CustomHeading",

        parent=styles["BodyText"],

        fontName="Helvetica-Bold",

        fontSize=13,

        leading=18,

        spaceBefore=8,

        spaceAfter=6,

        alignment=TA_LEFT,

        # Round 118: a heading must never be orphaned as the last
        # line of a page — keep it with the paragraph after it.
        keepWithNext=1
    )


    # Urdu heading — no bold Urdu font is bundled (only
    # NotoNaskhArabic-Regular), so headings are larger instead.
    urdu_heading_style = ParagraphStyle(

        "UrduHeading",

        parent=styles["BodyText"],

        fontName="NotoNaskhArabic",

        fontSize=14,

        leading=22,

        spaceBefore=8,

        spaceAfter=6,

        alignment=TA_RIGHT,

        keepWithNext=1
    )


    # Table header / cell text (Round 118)
    table_header_style = ParagraphStyle(

        "TableHeader",

        parent=styles["BodyText"],

        fontName="Helvetica-Bold",

        fontSize=10,

        leading=14,

        textColor=colors.white,

        alignment=TA_LEFT
    )

    table_cell_style = ParagraphStyle(

        "TableCell",

        parent=styles["BodyText"],

        fontName="Helvetica",

        fontSize=10,

        leading=14,

        alignment=TA_LEFT
    )


    # ------------------------------------------------
    # Title
    # ------------------------------------------------

    flowables = []


    if contains_urdu(title):

        title_text = prepare_urdu_text(
            sanitize_plain_text(title)
        )

        flowables.append(
            ("body", Paragraph(title_text, urdu_title_style))
        )

    else:

        clean_title, _ = clean_markdown_line(title)

        flowables.append(
            ("body", Paragraph(
                sanitize_paragraph_text(clean_title),
                title_style
            ))
        )


    # ------------------------------------------------
    # Content
    # ------------------------------------------------

    lines = content.split("\n")

    index = 0

    while index < len(lines):

        raw_line = lines[index]

        line = raw_line.strip()


        # Empty line
        if not line:

            flowables.append(("spacer", Spacer(1, 6)))

            index += 1

            continue


        # Horizontal rule ("---" / "***"): spacing, not text.
        if re.match(r"^([-*_])\1{2,}\s*$", line):

            flowables.append(("spacer", Spacer(1, 10)))

            index += 1

            continue


        # --------------------------------------------
        # Markdown table: collect consecutive "| ... |"
        # rows into one real table, drop the separator.
        # --------------------------------------------

        table_cells = parse_table_row(line)

        if table_cells is not None:

            rows = []

            while index < len(lines):

                row_cells = parse_table_row(
                    lines[index].strip()
                )

                if row_cells is None:
                    break

                if not is_table_separator_row(row_cells):
                    rows.append(row_cells)

                index += 1

            if rows:
                flowables.append((
                    "table",
                    build_table(
                        rows,
                        table_header_style,
                        table_cell_style
                    )
                ))

            continue


        # --------------------------------------------
        # Strip Markdown markers, then detect headings
        # on the cleaned text.
        # --------------------------------------------

        clean_line, markdown_heading = clean_markdown_line(line)

        has_following_content = any(
            later.strip()
            for later in lines[index + 1:]
        )

        heading = is_heading_line(
            clean_line,
            has_following_content,
            markdown_heading
        )

        index += 1


        # --------------------------------------------
        # Urdu line
        # --------------------------------------------

        if contains_urdu(clean_line):

            shaped_line = prepare_urdu_text(
                sanitize_plain_text(clean_line)
            )

            shaped_line = (
                shaped_line
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )

            flowables.append((
                "heading" if heading else "body",
                Paragraph(
                    shaped_line,
                    urdu_heading_style if heading else urdu_body_style
                )
            ))

        # --------------------------------------------
        # English line
        # --------------------------------------------

        else:

            flowables.append((
                "heading" if heading else "body",
                Paragraph(
                    sanitize_paragraph_text(clean_line),
                    heading_style if heading else body_style
                )
            ))


    # ------------------------------------------------
    # Page breaks (Round 118): a heading is never left
    # alone at the bottom of a page — wrap each heading
    # with the paragraph that follows it in KeepTogether.
    # ReportLab Paragraphs never split mid-glyph, so a line
    # like "Phone: 0322 7888437" cannot be sliced in half.
    # ------------------------------------------------

    story = []

    flow_index = 0

    while flow_index < len(flowables):

        kind, flowable = flowables[flow_index]

        if (
            kind == "heading"
            and flow_index + 1 < len(flowables)
            and flowables[flow_index + 1][0] == "body"
        ):
            story.append(KeepTogether([
                flowable,
                flowables[flow_index + 1][1],
            ]))
            flow_index += 2
        else:
            story.append(flowable)
            flow_index += 1


    # ------------------------------------------------
    # Build PDF
    # ------------------------------------------------

    document.build(
        story
    )


    buffer.seek(0)


    return buffer
