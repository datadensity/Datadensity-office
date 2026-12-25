"""Draws an `InvoiceDocument` as an A4 PDF with reportlab (D-043).

Layout only: the content is decided in `app/finance/invoice_document.py`.
The look follows the app (design-system.md) adapted to paper: white page,
black text, one orange rule, hairlines, square corners, no shading.
"""

import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.finance.invoice_document import InvoiceDocument

ORANGE = colors.HexColor("#ff6a00")
INK = colors.HexColor("#111111")
MUTED = colors.HexColor("#6b6b6b")
HAIRLINE = colors.HexColor("#d9d9d9")
WATERMARK = colors.HexColor("#ececec")

MARGIN = 18 * mm
WIDTH = A4[0] - 2 * MARGIN
# reportlab pads its page frame by 6 pt; margins are reduced by that much so
# tables and paragraphs both line up with MARGIN.
FRAME_PADDING = 6

FONT = "Helvetica"
BOLD = "Helvetica-Bold"


def _style(
    name: str, size: float = 9, *, bold: bool = False, color=INK, align=TA_LEFT, leading=None
):
    return ParagraphStyle(
        name,
        fontName=BOLD if bold else FONT,
        fontSize=size,
        leading=leading or size * 1.35,
        textColor=color,
        alignment=align,
    )


BODY = _style("body")
SMALL = _style("small", 8, color=MUTED)
LABEL = _style("label", 7.5, bold=True, color=MUTED)
SELLER = _style("seller", 15, bold=True, leading=19)
BUYER = _style("buyer", 10.5, bold=True)
TITLE = _style("title", 15, bold=True, color=ORANGE, align=TA_RIGHT, leading=19)
RIGHT = _style("right", 9, align=TA_RIGHT)
RIGHT_BOLD = _style("right-bold", 10.5, bold=True, align=TA_RIGHT)
CELL = _style("cell", 8.5)
CELL_RIGHT = _style("cell-right", 8.5, align=TA_RIGHT)
HEAD = _style("head", 7.5, bold=True, color=MUTED)
HEAD_RIGHT = _style("head-right", 7.5, bold=True, color=MUTED, align=TA_RIGHT)


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    # User text is escaped: Paragraph reads a small markup language.
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


def _lines(lines: list[str], style: ParagraphStyle = SMALL) -> list[Paragraph]:
    return [_p(line, style) for line in lines]


def _header(doc: InvoiceDocument) -> Table:
    left = [_p(doc.seller_name, SELLER), Spacer(1, 2 * mm), *_lines(doc.seller_lines)]
    right = [
        _p(doc.title, TITLE),
        Spacer(1, 2 * mm),
        _p(doc.number, RIGHT_BOLD),
    ]
    table = Table([[left, right]], colWidths=[WIDTH * 0.62, WIDTH * 0.38])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return table


def _parties(doc: InvoiceDocument) -> Table:
    buyer = [
        _p("BILL TO", LABEL),
        Spacer(1, 1.5 * mm),
        _p(doc.buyer_name, BUYER),
        *_lines(doc.buyer_lines),
    ]
    facts = Table(
        [[_p(label.upper(), LABEL), _p(value, RIGHT)] for label, value in doc.facts],
        colWidths=[WIDTH * 0.16, WIDTH * 0.22],
    )
    facts.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 1.2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    table = Table([[buyer, facts]], colWidths=[WIDTH * 0.62, WIDTH * 0.38])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return table


def _items(doc: InvoiceDocument) -> Table:
    widths = [0.05, 0.33, 0.07, 0.12, 0.12, 0.07, 0.11, 0.13]
    head = ["#", "Description", "Qty", "Rate", "Taxable", "Tax %", "Tax", "Amount"]
    rows = [[_p(h, HEAD if i < 2 else HEAD_RIGHT) for i, h in enumerate(head)]]
    for line in doc.lines:
        rows.append(
            [
                _p(line.position, CELL),
                _p(line.description, CELL),
                _p(line.quantity, CELL_RIGHT),
                _p(line.unit_price, CELL_RIGHT),
                _p(line.taxable, CELL_RIGHT),
                _p(line.tax_rate, CELL_RIGHT),
                _p(line.tax, CELL_RIGHT),
                _p(line.amount, CELL_RIGHT),
            ]
        )
    table = Table(rows, colWidths=[WIDTH * w for w in widths], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LINEABOVE", (0, 0), (-1, 0), 0.8, INK),
                ("LINEBELOW", (0, 0), (-1, 0), 0.5, INK),
                ("LINEBELOW", (0, 1), (-1, -1), 0.3, HAIRLINE),
            ]
        )
    )
    return table


def _totals(doc: InvoiceDocument) -> Table:
    rows = []
    for label, value in doc.totals:
        strong = label in ("Total", "Balance due")
        style = RIGHT_BOLD if strong else RIGHT
        rows.append([_p(label, style), _p(value, style)])
    table = Table(rows, colWidths=[WIDTH * 0.2, WIDTH * 0.22], hAlign="RIGHT")
    commands = [
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
    for i, (label, _) in enumerate(doc.totals):
        if label == "Total":
            commands.append(("LINEABOVE", (0, i), (-1, i), 0.8, INK))
    table.setStyle(TableStyle(commands))
    return table


def _block(title: str, body: list[Paragraph]) -> KeepTogether:
    return KeepTogether([_p(title, LABEL), Spacer(1, 1.2 * mm), *body, Spacer(1, 5 * mm)])


def _decorate(doc: InvoiceDocument):
    def draw(canvas: Canvas, template: SimpleDocTemplate) -> None:
        canvas.saveState()
        # The one accent: an orange rule across the top of every page.
        canvas.setFillColor(ORANGE)
        canvas.rect(0, A4[1] - 3 * mm, A4[0], 3 * mm, stroke=0, fill=1)
        if doc.watermark:
            canvas.setFillColor(WATERMARK)
            canvas.setFont(BOLD, 96)
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, -30, doc.watermark)
            canvas.rotate(-35)
            canvas.translate(-A4[0] / 2, -A4[1] / 2)
        canvas.setFillColor(MUTED)
        canvas.setFont(FONT, 7.5)
        canvas.drawString(MARGIN, 10 * mm, f"{doc.number}")
        canvas.drawRightString(A4[0] - MARGIN, 10 * mm, f"Page {template.page}")
        canvas.restoreState()

    return draw


def render_invoice_pdf(doc: InvoiceDocument) -> bytes:
    buffer = io.BytesIO()
    template = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN - FRAME_PADDING,
        rightMargin=MARGIN - FRAME_PADDING,
        topMargin=MARGIN - FRAME_PADDING,
        bottomMargin=MARGIN - FRAME_PADDING,
        title=f"{doc.title.title()} {doc.number}",
        author=doc.seller_name,
        creator="Datadensity office",
    )
    story: list = [
        _header(doc),
        Spacer(1, 9 * mm),
        _parties(doc),
        Spacer(1, 8 * mm),
        _items(doc),
        Spacer(1, 3 * mm),
        _totals(doc),
        Spacer(1, 6 * mm),
    ]
    if doc.amount_in_words:
        story.append(_block("AMOUNT IN WORDS", [_p(doc.amount_in_words, BODY)]))
    if doc.notes:
        story.append(_block("NOTES", [_p(doc.notes, BODY)]))
    if doc.payment_lines:
        story.append(_block("PAYMENT DETAILS", _lines(doc.payment_lines, BODY)))
    if doc.terms:
        story.append(_block("TERMS", [_p(doc.terms, SMALL)]))
    decorate = _decorate(doc)
    template.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
