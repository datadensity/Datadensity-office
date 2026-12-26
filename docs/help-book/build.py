"""Builds the Datadensity office help book: a PDF guide for the business owner and their team.

    uv run --project backend python docs/help-book/build.py --url https://app.example.com

--url   the address of your Datadensity office deployment; without it the book says
        "your company's Datadensity office address" and leaves a line to write it in.
--out   where to write the PDF (default: Datadensity-Office-Help-Book.pdf in the repo root).

Uses Segoe UI on Windows or DejaVu Sans on Linux when present, else Helvetica.
"""

import argparse
from datetime import date
from pathlib import Path

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Frame,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

_args = argparse.ArgumentParser(description="Build the Datadensity office help book PDF.")
_args.add_argument(
    "--url", default="", help="the app's address, e.g. https://ledgerpilot.example.com"
)
_args.add_argument(
    "--out",
    default=str(Path(__file__).resolve().parents[2] / "Datadensity-Office-Help-Book.pdf"),
    help="output PDF path",
)
ARGS = _args.parse_args()
OUT = ARGS.out
URL = ARGS.url.rstrip("/")
# How the address reads in a sentence, and the portal's address.
ADDRESS = f"<b>{URL}</b>" if URL else "your company's Datadensity office address"
PORTAL = (
    f"<b>{URL}/portal</b>"
    if URL
    else "your company's Datadensity office address followed by <b>/portal</b>"
)

_FONTS = [
    ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
]
for regular, bold in _FONTS:
    if Path(regular).exists() and Path(bold).exists():
        pdfmetrics.registerFont(TTFont("UI", regular))
        pdfmetrics.registerFont(TTFont("UI-Bold", bold))
        pdfmetrics.registerFontFamily(
            "UI", normal="UI", bold="UI-Bold", italic="UI", boldItalic="UI-Bold"
        )
        break
else:  # reportlab's built-in Helvetica: Latin text only, which is all the book uses
    from reportlab.lib.fonts import addMapping

    for name, base in (("UI", "Helvetica"), ("UI-Bold", "Helvetica-Bold")):
        addMapping(name, 0, 0, base)
    pdfmetrics.registerFontFamily("UI", normal="Helvetica", bold="Helvetica-Bold")

INK = HexColor("#111111")
MUTED = HexColor("#5c5c5c")
ORANGE = HexColor("#e8590c")
PEACH = HexColor("#fce8d6")
LINE = HexColor("#dddddd")
SOFT = HexColor("#f6f4f1")

W, H = A4
MARGIN = 20 * mm

body = ParagraphStyle(
    "body", fontName="UI", fontSize=10.5, leading=15.5, textColor=INK, spaceAfter=6
)
small = ParagraphStyle("small", parent=body, fontSize=9, leading=13, textColor=MUTED)
h1 = ParagraphStyle(
    "h1", fontName="UI-Bold", fontSize=20, leading=25, textColor=INK, spaceBefore=0, spaceAfter=4
)
kicker = ParagraphStyle(
    "kicker", fontName="UI-Bold", fontSize=8.5, leading=11, textColor=ORANGE, spaceAfter=2
)
h2 = ParagraphStyle(
    "h2", fontName="UI-Bold", fontSize=12.5, leading=17, textColor=INK, spaceBefore=12, spaceAfter=4
)
lead = ParagraphStyle(
    "lead", parent=body, fontSize=11.5, leading=17, textColor=MUTED, spaceAfter=10
)
step = ParagraphStyle("step", parent=body, leftIndent=0, spaceAfter=3)
cell = ParagraphStyle("cell", parent=body, fontSize=9.5, leading=13.5, spaceAfter=0)
cellb = ParagraphStyle("cellb", parent=cell, fontName="UI-Bold")
quote = ParagraphStyle("quote", parent=body, fontSize=10.5, leading=15, textColor=INK, spaceAfter=0)


def P(text, style=body):
    return Paragraph(text, style)


def section(number, title, intro=None):
    out = [CondPageBreak(60 * mm), Spacer(1, 14), P(f"SECTION {number}", kicker), P(title, h1)]
    out.append(
        Table(
            [[""]],
            colWidths=[18 * mm],
            rowHeights=[2],
            style=[("BACKGROUND", (0, 0), (-1, -1), ORANGE)],
            hAlign="LEFT",
        )
    )
    out.append(Spacer(1, 8))
    if intro:
        out.append(P(intro, lead))
    return out


def steps(items):
    rows = [
        [P(f"<b>{i}</b>", ParagraphStyle("n", parent=cell, textColor=ORANGE)), P(t, cell)]
        for i, t in enumerate(items, 1)
    ]
    t = Table(rows, colWidths=[8 * mm, W - 2 * MARGIN - 8 * mm], hAlign="LEFT")
    t.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return [t, Spacer(1, 4)]


def bullets(items):
    rows = [
        [
            P("■", ParagraphStyle("b", parent=cell, textColor=ORANGE, fontSize=6, leading=13.5)),
            P(t, cell),
        ]
        for t in items
    ]
    t = Table(rows, colWidths=[6 * mm, W - 2 * MARGIN - 6 * mm], hAlign="LEFT")
    t.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return [t, Spacer(1, 4)]


def box(title, lines, color=PEACH, edge=ORANGE):
    content = [P(f"<b>{title}</b>", cell)] + [P(x, cell) for x in lines]
    t = Table([[content]], colWidths=[W - 2 * MARGIN])
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), color),
                ("LINEBEFORE", (0, 0), (0, -1), 3, edge),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
            ]
        )
    )
    return [Spacer(1, 4), KeepTogether(t), Spacer(1, 8)]


def says(lines):
    rows = [[P(f"“{x}”", quote)] for x in lines]
    t = Table(rows, colWidths=[W - 2 * MARGIN])
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SOFT),
                ("LINEBELOW", (0, 0), (-1, -2), 0.5, white),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return [t, Spacer(1, 8)]


def table(header, rows, widths):
    data = [[P(f"<b>{h}</b>", cell) for h in header]] + [
        [P(c, cellb if i == 0 else cell) for i, c in enumerate(r)] for r in rows
    ]
    total = W - 2 * MARGIN
    t = Table(data, colWidths=[w * total for w in widths], repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), PEACH),
                ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return [t, Spacer(1, 8)]


# ---------------------------------------------------------------- pages


def cover(c, doc):
    c.saveState()
    c.setFillColor(INK)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setFillColor(ORANGE)
    c.rect(MARGIN, H - 70 * mm, 24 * mm, 3, stroke=0, fill=1)
    c.setFont("UI-Bold", 11)
    c.drawString(MARGIN, H - 62 * mm, "DATADENSITY OFFICE")
    c.setFillColor(white)
    c.setFont("UI-Bold", 38)
    c.drawString(MARGIN, H - 95 * mm, "Help Book")
    c.setFont("UI", 15)
    c.setFillColor(HexColor("#bdbdbd"))
    c.drawString(MARGIN, H - 107 * mm, "How to run your invoices, bills and expenses")
    c.drawString(MARGIN, H - 115 * mm, "with Datadensity office. No accounting knowledge needed.")
    c.setFillColor(ORANGE)
    c.setFont("UI-Bold", 11)
    c.drawString(MARGIN, 40 * mm, "Open the app")
    c.setFillColor(white)
    c.setFont("UI", 13)
    if URL:
        c.drawString(MARGIN, 32 * mm, URL)
    else:
        c.setStrokeColor(HexColor("#8a8a8a"))
        c.setLineWidth(0.6)
        c.line(MARGIN, 31 * mm, MARGIN + 110 * mm, 31 * mm)
    c.setFillColor(HexColor("#8a8a8a"))
    c.setFont("UI", 9)
    c.drawString(MARGIN, 22 * mm, f"Use Google Chrome or Microsoft Edge  ·  {date.today():%B %Y}")
    c.restoreState()


def page(c, doc):
    c.saveState()
    c.setStrokeColor(LINE)
    c.setLineWidth(0.5)
    c.line(MARGIN, H - 13 * mm, W - MARGIN, H - 13 * mm)
    c.setFont("UI-Bold", 8)
    c.setFillColor(ORANGE)
    c.drawString(MARGIN, H - 11 * mm, "DATADENSITY OFFICE")
    c.setFont("UI", 8)
    c.setFillColor(MUTED)
    c.drawRightString(W - MARGIN, H - 11 * mm, "Help Book")
    c.drawRightString(W - MARGIN, 11 * mm, str(doc.page))
    c.restoreState()


doc = BaseDocTemplate(
    OUT,
    pagesize=A4,
    leftMargin=MARGIN,
    rightMargin=MARGIN,
    topMargin=22 * mm,
    bottomMargin=20 * mm,
    title="Datadensity office Help Book",
    author="Datadensity office",
    subject="How to use Datadensity office",
)
frame = Frame(
    MARGIN,
    20 * mm,
    W - 2 * MARGIN,
    H - 42 * mm,
    id="f",
    leftPadding=0,
    rightPadding=0,
    topPadding=0,
    bottomPadding=0,
)
doc.addPageTemplates(
    [
        PageTemplate(id="cover", frames=[frame], onPage=cover),
        PageTemplate(id="page", frames=[frame], onPage=page),
    ]
)

s = [NextPageTemplate("page"), PageBreak()]

# ---------------------------------------------------------------- contents
s += [P("CONTENTS", kicker), P("What's inside", h1), Spacer(1, 6)]
toc = [
    ("1", "What Datadensity office does for you"),
    ("2", "Opening the app and signing in"),
    ("3", "Setting up for the first time (owner)"),
    ("4", "Finding your way around"),
    ("5", "The Copilot: just ask, by typing or by voice"),
    ("6", "Sending bills and documents to Datadensity office"),
    ("7", "Invoices: create, approve, send, get paid"),
    ("8", "Expenses and bills"),
    ("9", "Bank and cash accounts"),
    ("10", "People: welcoming a new employee"),
    ("11", "Reimbursements: paying back employees' expenses"),
    ("12", "The employee portal: a guide for your employees"),
    ("13", "Offboarding: when someone leaves"),
    ("14", "Payroll and TDS: paying salaries every month"),
    ("15", "Documents and Inbox: checking what arrived"),
    ("16", "Customers and vendors"),
    ("17", "Approvals"),
    ("18", "Where your records are kept"),
    ("19", "Good habits"),
    ("20", "When something looks wrong"),
    ("", "One-page summary"),
]
rows = [[P(f"<font color='#e8590c'><b>{n}</b></font>", cell), P(t, cell)] for n, t in toc]
t = Table(rows, colWidths=[12 * mm, W - 2 * MARGIN - 12 * mm], hAlign="LEFT")
t.setStyle(
    TableStyle(
        [
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ]
    )
)
s += [t, PageBreak()]

# ---------------------------------------------------------------- 1
s += section(
    1,
    "What Datadensity office does for you",
    "Datadensity office is your finance assistant. You tell it what happened, or send it the paperwork, "
    "and it prepares the invoice or expense for you. Nothing becomes final until a person approves it.",
)
s += bullets(
    [
        "<b>Makes invoices</b> for your customers, with GST worked out, and gives you a ready PDF to send.",
        "<b>Reads bills and receipts</b> you email or upload, and drafts the expense for you to check.",
        "<b>Answers questions</b> about your money: what is overdue, what you owe, how much came in this month.",
        "<b>Keeps everything filed</b> in your own Google Sheet and Google Drive, sorted by customer and vendor.",
    ]
)
s += box(
    "The one rule to remember",
    [
        "Datadensity office <b>prepares</b>, you <b>decide</b>. It drafts, a person approves. "
        "Always read a draft before approving it, especially the amounts.",
    ],
)

# ---------------------------------------------------------------- 2
s += section(2, "Opening the app and signing in")
s += steps(
    [
        f"Open <b>Google Chrome</b> or <b>Microsoft Edge</b> and go to {ADDRESS}.",
        "Click <b>Sign in with Google</b> and choose your work Google account: the one the owner invited.",
        "You land on the <b>Overview</b>. Bookmark this page so you can open it in one click next time.",
    ]
)
s += box(
    "Good to know",
    [
        "■ You stay signed in. You don't need to sign in every day.",
        "■ If the first visit of the day is slow, wait a minute: the server may be starting up.",
        "■ Use Chrome or Edge. Voice typing does not work in Brave or Firefox.",
        "■ It also works on a phone: open the same address in Chrome on Android or Safari on iPhone.",
    ],
    color=SOFT,
    edge=LINE,
)

# ---------------------------------------------------------------- 3
s += section(
    3,
    "Setting up for the first time (owner)",
    "Done once, by the company's owner, the first time anyone signs in. "
    "Everyone else skips this section: the owner invites them and they just sign in.",
)
s.append(P("The three setup screens", h2))
s += steps(
    [
        "<b>Organisation.</b> Type the company name, check the currency (INR) and time zone, "
        "and press <b>Create organisation</b>.",
        "<b>Google Drive.</b> Press <b>Connect Google Drive</b> and allow access. "
        "The app can only see the files it creates itself, nothing else in your Drive.",
        "<b>Spreadsheet.</b> Press <b>Create spreadsheet</b>. A folder named "
        "<b>Datadensity office — your company</b> appears in your Drive, with the finance "
        "spreadsheet inside. Then press <b>Go to dashboard</b>.",
    ]
)
s.append(P("Then, before the first invoice or salary", h2))
s += table(
    ["Where", "What to do"],
    [
        [
            "Settings → Invoice details",
            "Legal name, GSTIN, address, bank details, UPI ID and payment terms, as they should print on invoices.",
        ],
        [
            "Integrations → Channels",
            "Press <b>Connect Gmail</b>. There is one mailbox for the company: the app reads its new mail and sends welcome emails, payslips and letters from it. "
            "If an admin presses <b>Use my mailbox instead</b>, the app asks first, then reads and sends from the admin's mailbox.",
        ],
        [
            "Settings → HR",
            "Company policies for new employees, and the salary split (Basic 50%, HRA 20% by default).",
        ],
        ["Banking", "Add your bank accounts and a Cash account (Section 9)."],
        [
            "Settings → Team",
            "<b>Invite by email</b> each person who will use the app: <b>Admin</b> can do everything, <b>Member</b> day-to-day work. "
            "Everyone works in the same company spreadsheet, which stays in the owner's Google Drive.",
        ],
    ],
    [0.3, 0.7],
)
s += box(
    "Good to know",
    [
        "■ The Overview shows a short setup checklist until these steps are done.",
        "■ The app does not email the invite: tell each person the app's address. They sign in with the Google account you invited and join automatically.",
    ],
    color=SOFT,
    edge=LINE,
)

# ---------------------------------------------------------------- 4
s += section(
    4,
    "Finding your way around",
    "The menu on the left takes you to every part of the app. It has two groups, <b>Finance</b> and <b>HR</b>: "
    "click a group's name to fold it away or open it again, and the app remembers your choice. "
    "A small number next to an item means something is waiting for you there.",
)
s += table(
    ["Menu item", "What it's for"],
    [
        [
            "Overview",
            "Today at a glance: money coming in, money going out, what is overdue, and what needs you.",
        ],
        [
            "Copilot",
            "Ask in plain words. Create invoices and expenses or ask questions, by typing or speaking.",
        ],
        ["Inbox", "Emails Datadensity office received, and what it did with each one."],
        ["Documents", "Every bill, receipt and invoice file you sent. Upload new ones here."],
        [
            "Invoices",
            "Bills you send to customers. Filter by Drafts, Awaiting approval, Sent, Overdue, Paid.",
        ],
        ["Expenses", "Money you spend: bills from vendors, receipts, travel and so on."],
        [
            "Banking",
            "Your bank accounts (e.g. HDFC), cash, cards and wallets, with the balance of each, like a passbook.",
        ],
        ["Approvals", "Records waiting for someone to approve or reject them."],
        ["Contacts", "Your customers and vendors."],
        [
            "HR → People",
            "Your employees: onboarding links, their details and documents, ID cards. Owners and admins only.",
        ],
        [
            "HR → Reimbursements",
            "Expense claims from employees, to approve and pay back. Owners and admins only.",
        ],
        [
            "Integrations",
            "Connections to Google Drive, the spreadsheet, Gmail, Slack and WhatsApp, and the <b>Company memory</b>: "
            "the emails, chats and files the Copilot can search.",
        ],
        [
            "Settings",
            "Company details printed on invoices, HR policies, team members and approval rules.",
        ],
    ],
    [0.22, 0.78],
)

# ---------------------------------------------------------------- 4
s += section(
    5,
    "The Copilot: just ask",
    "The Copilot is the quickest way to use Datadensity office. Type or say what you want in normal language, "
    "the way you'd tell an accountant.",
)
s.append(P("To create something", h2))
s += says(
    [
        "Create an invoice for ABC Technologies for 25,000 rupees for software development, plus 18% GST, due in 15 days.",
        "Record an expense of 450 for an Uber ride today, paid by card.",
        "Add a new customer called Sharma Traders, email accounts@sharmatraders.in.",
        "Received 25000 from ABC Technologies into HDFC.",
        "Paid 1,800 to Ramesh Stationers for printer paper, by cash.",
    ]
)
s.append(P("To ask a question", h2))
s += says(
    [
        "Which invoices are overdue?",
        "How much do we owe vendors?",
        "Which customers have outstanding invoices?",
        "What's our bank balance?",
    ]
)
s.append(P("To find anything: emails, chats, files", h2))
s += says(
    [
        "Bring out all the invoices over 2.5 lakh from my email.",
        "What did Airtel bill us in December?",
        "Find the email where the landlord sent the new rent agreement.",
        "What did we agree with Globex about the discount?",
        "What was said in the sales channel on Slack last week?",
        "When did Suresh say the truck would reach Nashik? It was on WhatsApp.",
    ]
)
s += box(
    "The company memory",
    [
        "■ The app keeps the company's emails (received and sent), Slack channels, WhatsApp messages to the business "
        "number and every document, as they come and from the last 3 years. Old ones are only searchable: "
        "they never fill your Inbox or Documents.",
        "■ Amounts come from the documents attached to emails, as the app read them. "
        "An invoice written in the email itself (an order confirmation, for example) is saved as a PDF and read too, "
        "even when the subject doesn't say “invoice”.",
        "■ For old emails the app works out the amount by itself, without AI, and says so. Check those before you rely on them.",
        "■ Emails, Slack messages and documents have a link that opens the original. WhatsApp messages show their text.",
        "■ Only owners and admins can search it. In Slack, ask in a direct message to the app: it won't answer in a channel, "
        "where everyone could read it.",
        "■ Tell your staff that company email and channels are kept and searchable. Private messages between people are not.",
    ],
)
s.append(P("To add old WhatsApp chats, groups or personal numbers", h2))
s += steps(
    [
        "WhatsApp doesn't let any app read these, so you hand them over yourself. On the phone, open the chat, open its menu "
        "and choose <b>Export chat</b>, then <b>Without media</b>. Send the file to your computer.",
        "In Datadensity office: <b>Integrations → Company memory → Add a WhatsApp chat</b>, and choose the file.",
        "Do it again whenever you like. Only the new messages are added.",
    ]
)
s.append(P("What happens next", h2))
s += steps(
    [
        "Datadensity office shows a <b>draft card</b> with the customer, the lines and the total, including GST.",
        "Check it. If anything is wrong, just say so in the next message, e.g. “make it 30,000” or “due in 30 days”.",
        "When it's right, press <b>Create draft</b>. Then open it and approve it (see Section 7).",
    ]
)

s.append(P("Speaking instead of typing", h2))
s += steps(
    [
        "Pick the language under the message box: <b>EN</b> for English or the <b>Hindi</b> button next to it.",
        "Press <b>Speak</b>. The first time, Chrome asks to use the microphone: press <b>Allow</b>.",
        "Talk normally. Your words appear in the box as you speak.",
        "Press <b>Stop</b>. Read the text and correct anything that was misheard.",
        "Press <b>Enter</b> (or the <b>Send</b> button) to send it.",
    ]
)
s += box(
    "Tips for voice",
    [
        "■ Nothing is sent until you press Enter, so you can always check first.",
        "■ Say amounts clearly: “twenty-five thousand rupees”. Then check the number in the box.",
        "■ Spell unusual names, or type them after speaking.",
        "■ Voice needs Chrome, Edge or Safari, and an internet connection.",
    ],
)
s += box(
    "Keys and chats",
    [
        "■ <b>Enter</b> sends. <b>Shift + Enter</b> starts a new line.",
        "■ Your chats are kept. Go to another page and come back: the chat is still there, even if the reply was still coming.",
        "■ <b>New chat</b> starts a fresh one. Earlier chats are listed under <b>History</b>; click one to open it, or × to delete it.",
        "■ Your chats are private: no one else in the company can see them.",
    ],
    color=SOFT,
    edge=LINE,
)

# ---------------------------------------------------------------- 5
s += section(
    6,
    "Sending bills and documents to Datadensity office",
    "When a vendor sends you a bill, or you get a receipt, give it to Datadensity office. "
    "It reads the document, checks the numbers and drafts the expense or invoice for you.",
)
s.append(P("Option A: forward it by email (easiest)", h2))
s += steps(
    [
        "Forward the email, or send the file as an attachment, to: <b>______________________________</b> "
        "<font color='#5c5c5c'>(your Datadensity office mailbox, filled in by your team)</font>",
        "Put the word <b>Invoice</b> or <b>Bill</b> in the subject line.",
        "Within about 5 minutes it appears in <b>Documents</b> and the <b>Inbox</b>.",
    ]
)
s += box(
    "Documents from WhatsApp or Slack",
    [
        "Save or forward the file to your email, then send it to the Datadensity office mailbox with "
        "<b>Invoice</b> in the subject. That's all.",
    ],
)
s.append(P("Option B: upload it", h2))
s += steps(
    [
        "Open <b>Documents</b>.",
        "Drag the file onto the upload area, or click it to choose files. PDF, JPEG or PNG; a clear phone photo of a receipt works too.",
        "Wait a few seconds while Datadensity office reads it, then open it to review.",
    ]
)
s.append(P("Then check it", h2))
s += steps(
    [
        "Open the document. The original file is shown next to what Datadensity office read from it.",
        "Look at any notes marked <b>Problem</b>, <b>Decide</b> or <b>Check</b>, and fix what's needed.",
        "Press <b>Create expense</b> (for a bill you must pay) or <b>Create invoice</b> (for one you issued).",
    ]
)
s.append(
    P(
        "If you upload the same file twice, Datadensity office notices and won't record it again.",
        small,
    )
)

# ---------------------------------------------------------------- 6
s += section(7, "Invoices: create, approve, send, get paid")
s.append(P("Every invoice moves through these steps:", body))
flow = Table(
    [
        [
            P(f"<b>{x}</b>", ParagraphStyle("f", parent=cell, alignment=1))
            for x in ["Draft", "→", "Approved", "→", "Sent", "→", "Paid"]
        ]
    ],
    colWidths=[28 * mm, 8 * mm, 28 * mm, 8 * mm, 28 * mm, 8 * mm, 28 * mm],
    hAlign="LEFT",
)
flow.setStyle(
    TableStyle(
        [
            ("BACKGROUND", (0, 0), (0, 0), PEACH),
            ("BACKGROUND", (2, 0), (2, 0), PEACH),
            ("BACKGROUND", (4, 0), (4, 0), PEACH),
            ("BACKGROUND", (6, 0), (6, 0), PEACH),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]
    )
)
s += [flow, Spacer(1, 8)]
s.append(P("Create an invoice", h2))
s += bullets(
    [
        "<b>Fastest:</b> ask the Copilot (Section 5).",
        "<b>By hand:</b> Invoices → <b>New invoice</b>. Choose the customer, add the lines and tax rate, and save.",
    ]
)
s.append(P("Approve it", h2))
s += bullets(
    [
        "Open the invoice and check the customer, lines, GST and total.",
        "Press <b>Approve</b>. If your company requires someone else to approve, press <b>Submit for approval</b> instead.",
        "Need to change something? Use <b>Edit</b> on a draft, or <b>Return to draft</b> on an approved one.",
    ]
)
s.append(P("Send it", h2))
s += bullets(
    [
        "Press <b>Download PDF</b> and send the file to your customer by email or WhatsApp. "
        "With your GSTIN filled in under Settings, the PDF is a proper tax invoice.",
        "Press <b>Mark as sent</b> so Datadensity office knows it went out and can track when it becomes overdue.",
    ]
)
s.append(P("Record the payment", h2))
s += bullets(
    [
        "When money arrives, open the invoice. Under <b>Record payment</b> enter the amount, choose the account it came "
        "into (<b>Received into</b>, e.g. HDFC), the date and, if you like, the UTR or cheque number. Press <b>Record payment</b>.",
        "The payment appears under <b>Payments received</b> on the invoice and in that account's passbook (Section 9).",
        "A part payment is fine: the invoice shows the balance still due. When it's fully paid it moves to <b>Paid</b>.",
    ]
)
s.append(P("Cancel it", h2))
s += bullets(
    [
        "Press <b>Cancel invoice</b> to cancel a wrong invoice. This can't be undone, so the invoice number stays on record as cancelled.",
    ]
)

# ---------------------------------------------------------------- 7
s += section(
    8,
    "Expenses and bills",
    "Expenses are the money going out: vendor bills, rent, software, travel, receipts.",
)
s += bullets(
    [
        "<b>From a document:</b> email or upload the bill (Section 6), then press <b>Create expense</b>.",
        "<b>From the Copilot:</b> “Record 1,200 for office supplies from Ramesh Stationers, paid today.”",
        "<b>By hand:</b> Expenses → <b>Record expense</b>.",
        "Approve it the same way as an invoice. When you pay a bill, open it, choose <b>Paid from</b> (e.g. HDFC or Cash) "
        "and press <b>Mark as paid</b>. The account's balance goes down by the bill's total.",
        "Already paid when you record it? Choose <b>Already paid</b> and pick the account under <b>Paid from</b>.",
        "Use the filters at the top (Drafts, Awaiting approval, Approved) to see what still needs doing.",
    ]
)

# ---------------------------------------------------------------- 8
s += section(
    9,
    "Bank and cash accounts",
    "Like the bank and cash books in Tally: every rupee that comes in or goes out lands in an account, "
    "so you always know how much is in HDFC and how much cash is in hand.",
)
s.append(P("Set up your accounts (once)", h2))
s += steps(
    [
        "Open <b>Banking</b> and press <b>Add account</b>.",
        "Choose the type: <b>Bank account</b>, <b>Cash</b>, <b>Credit card</b> or <b>Wallet / UPI</b>.",
        "Give it a name you'll recognise, e.g. <b>HDFC Current</b> or <b>Cash in hand</b>. The Copilot understands this name.",
        "Enter the <b>Opening balance</b>: what the account holds today (check your bank app or count the cash). "
        "Bank name, account number and IFSC are optional.",
        "Press <b>Add account</b>. Repeat for each account. The first one becomes the <b>default</b>: payments go there unless you choose another.",
    ]
)
s.append(P("How money gets into the accounts", h2))
s += table(
    ["When", "What you do", "What happens to the balance"],
    [
        [
            "A customer pays an invoice",
            "Invoice → <b>Record payment</b> → choose <b>Received into</b>",
            "Goes up",
        ],
        ["You pay a bill", "Expense → choose <b>Paid from</b> → <b>Mark as paid</b>", "Goes down"],
        [
            "You withdraw cash from the bank",
            "Banking → <b>Transfer</b> → from HDFC to Cash",
            "HDFC down, Cash up",
        ],
        [
            "You deposit cash in the bank",
            "Banking → <b>Transfer</b> → from Cash to HDFC",
            "Cash down, HDFC up",
        ],
        [
            "Other money in or out (capital, a loan, bank charges, interest)",
            "Banking → <b>New entry</b> → <b>Money in</b> or <b>Money out</b>",
            "Up or down",
        ],
    ],
    [0.30, 0.44, 0.26],
)
s.append(P("Checking an account", h2))
s += bullets(
    [
        "The <b>Banking</b> page shows every account with its balance, and all money in and out below. "
        "Use the account picker to see one account only.",
        "Open an account to see its <b>passbook</b>: each entry with the balance after it, the same as a bank passbook. "
        "Compare it with your bank statement now and then.",
        "The <b>Overview</b> also shows the balance of each account under <b>Bank &amp; cash</b>.",
    ]
)
s.append(P("Fixing a mistake", h2))
s += bullets(
    [
        "Press <b>Void</b> next to the wrong entry and give a short reason. Nothing is deleted: the entry stays, crossed out, and stops counting.",
        "Voiding an invoice payment puts that amount back as due on the invoice. Voiding a bill payment makes the bill unpaid again. "
        "Voiding one side of a transfer voids both sides.",
        "Then record it again correctly.",
    ]
)
s += box(
    "Good to know",
    [
        "■ Payments recorded before you added accounts are not in any account. Your opening balance already includes them.",
        "■ Use <b>Make default</b> on an account to change where payments go when you don't choose. "
        "<b>Archive</b> an account you no longer use; its history is kept.",
        "■ In the Copilot, say the account: “into HDFC”, “paid by cash”. If you don't, the default account is used.",
    ],
    color=SOFT,
    edge=LINE,
)

# ---------------------------------------------------------------- 9 People
s += section(
    10,
    "People: welcoming a new employee",
    "Add someone by name, role and email; the app emails them a link and does the paperwork: "
    "their details, documents, a joining letter and an ID card. Only owners and admins see People.",
)
s.append(P("Before the first time (once)", h2))
s += steps(
    [
        "<b>Integrations → Gmail:</b> connect (or reconnect) the company mailbox and allow Datadensity office to <b>send</b> email. "
        "The onboarding link and the welcome email go out from this address.",
        "<b>Settings → HR:</b> read the <b>Terms and policies</b>. It is a starting template for Indian companies: "
        "have your lawyer or CA review it and change what doesn't fit your company, then press <b>Save</b>.",
        "In the same panel, fill in who signs the joining letter and their title, e.g. <b>Director</b>.",
    ]
)
s.append(P("Adding an employee", h2))
s += steps(
    [
        "Open <b>People</b> and press <b>Add employee</b>.",
        "Enter the <b>full name</b> (as on their PAN card), the <b>role</b>, e.g. Accountant, their <b>personal email</b> "
        "and the <b>monthly gross salary</b> (before deductions). Department and joining date are optional.",
        "Press <b>Add and email the link</b>. The screen says <b>Emailed to</b> their address. "
        "The link works <b>once</b> and only for <b>24 hours</b>.",
        "If the screen says the email wasn't sent (for example, Gmail isn't connected), press <b>Copy link</b> "
        "and send it yourself on WhatsApp. The link is shown only at this moment.",
    ]
)
s.append(P("What the employee does", h2))
s += bullets(
    [
        "They open the link on their phone or computer and fill in their personal details, contact details, an emergency contact, "
        "PAN and Aadhaar numbers and, if they like, their bank account for salary.",
        "They upload a <b>photo</b> of themselves, their <b>PAN card</b> and the <b>front of their Aadhaar card</b> (the back is optional).",
        "They read the company's terms and policies to the end, accept them, and choose a 6-digit <b>PIN</b> for the employee portal.",
        "Within a minute they receive a welcome email with their <b>joining letter</b> (PDF, with the policies and their salary attached) "
        "and their <b>E-ID card</b> (an image they can print). Their <b>employee code</b>, e.g. ABC-0001, is on the card.",
    ]
)
s.append(P("Afterwards", h2))
s += table(
    ["I want to…", "Do this"],
    [
        [
            "See or correct someone's details",
            "People → open the employee → <b>Edit</b>. The ID card shows the change at once.",
        ],
        [
            "Change a salary",
            "People → open the employee → <b>Edit</b> → <b>Salary</b>. Employees added before salaries existed show “Not set”.",
        ],
        ["See their Aadhaar, PAN or photo", "People → open the employee → <b>Documents</b>"],
        [
            "Download the ID card or joining letter",
            "People → open the employee → <b>E-ID card</b> or <b>Joining letter</b>",
        ],
        ["Send the welcome email again", "People → open the employee → <b>Resend</b>"],
        [
            "The link expired or got lost",
            "People → open the employee → <b>Email a new link</b>. It goes to their email again; the old link stops working.",
        ],
    ],
    [0.36, 0.64],
)
s += box(
    "Good to know",
    [
        "■ The full Aadhaar number is never kept: it is checked, then only its last 4 digits are saved.",
        "■ The documents are stored in your Google Drive under <b>Datadensity office → HR</b>, one folder per employee. "
        "Don't share that folder widely: these are identity documents.",
        "■ The employee register is the <b>Employees</b> tab of your Finance spreadsheet.",
        "■ The PIN they chose is how they sign in to the <b>employee portal</b> (section 12).",
    ],
    color=SOFT,
    edge=LINE,
)

# ---------------------------------------------------------------- 10 Reimbursements
s += section(
    11,
    "Reimbursements: paying back employees' expenses",
    "When an employee spends their own money on work, a cab to a client, a meal with a customer, "
    "office supplies, they claim it in the employee portal with the receipt. You approve it, "
    "and Datadensity office records it as an expense and tracks the payment back to them.",
)
s += steps(
    [
        "A number next to <b>HR → Reimbursements</b> (and on the Overview) tells you a claim is waiting. Open it.",
        "Check the claim: date, category, what it was for, the amount and the <b>receipt</b> shown beside it. "
        "If there is no receipt, the employee's reason is shown instead.",
        "Choose what to <b>Book as</b> (e.g. Travel). Datadensity office suggests one from the employee's category.",
        "Press <b>Approve</b>. An approved expense is created under <b>Expenses</b> in the employee's name, "
        "with the claim number (e.g. RMB-0001) as its reference. Or press <b>Reject…</b> and write the reason.",
        "When you have transferred the money, open the claim again, choose the account it was <b>paid from</b> "
        "(e.g. HDFC), the date and the bank reference if you have one, and press <b>Mark as paid</b>.",
    ]
)
s += box(
    "Good to know",
    [
        "■ The employee gets an email when their claim is approved, not approved, and paid, from your company Gmail.",
        "■ Paying a claim moves the bank balance, just like paying any other bill (section 9).",
        "■ The tabs <b>Waiting</b>, <b>To pay</b>, <b>Paid</b> and <b>Rejected</b> show where every claim stands.",
        "■ Receipts are saved in the employee's folder in Google Drive; the <b>Reimbursements</b> tab of the spreadsheet lists every claim.",
    ],
    color=SOFT,
    edge=LINE,
)

# ---------------------------------------------------------------- 11 Employee portal
s += section(
    12,
    "The employee portal: a guide for your employees",
    "Your employees have their own small page, separate from the app you use. "
    "Share this section with them.",
)
s.append(P("Signing in", h2))
s += steps(
    [
        f"Open {PORTAL} on a phone or computer.",
        "Type the <b>employee code</b> printed on the ID card (e.g. ABC-0001) and the 6-digit <b>PIN</b> chosen when joining. Press <b>Sign in</b>.",
        "The page shows their details, the ID card to download, and the joining letter.",
    ]
)
s.append(P("Claiming an expense", h2))
s += steps(
    [
        "Press <b>New claim</b>.",
        "Fill in the date, choose a category, write what it was for and the amount.",
        "Add a photo or PDF of the <b>receipt</b>. No receipt (for example an auto fare paid in cash)? "
        "Tick <b>I don't have a receipt</b> and explain why.",
        "Press <b>Send for approval</b>. The claim shows <b>Waiting</b>, then <b>Approved</b> and <b>Paid</b>, "
        "or <b>Rejected</b> with the reason. A waiting claim can be withdrawn.",
    ]
)
s.append(P("PIN problems", h2))
s += table(
    ["Situation", "What happens"],
    [
        [
            "Forgot the PIN",
            "The employee asks you. Open them in People → <b>PIN reset link</b>, copy it and send it to them. "
            "It works once, for 24 hours, and lets them choose a new PIN.",
        ],
        [
            "Too many wrong PINs",
            "After 5 wrong tries the code is locked for 15 minutes (longer if it continues). "
            "The employee page in People shows it. A PIN reset link unlocks it.",
        ],
        [
            "Wants a new PIN",
            "In the portal: <b>Change PIN</b>. Other phones signed in as them are signed out.",
        ],
    ],
    [0.28, 0.72],
)
s.append(
    P(
        "After leaving, the portal stays open, read-only, for 90 days: they can download their documents, "
        "including the relieving letter, and follow their claims, but can't make new ones.",
        small,
    )
)
s += box(
    "Keep it safe",
    [
        "Send PIN reset links only to the employee themselves. Anyone with their code and PIN can see their details "
        "and make claims in their name.",
    ],
)

# ---------------------------------------------------------------- 12 Offboarding
s += section(
    13,
    "Offboarding: when someone leaves",
    "Record the last working day once. Datadensity office does the rest on that day: "
    "the employee is marked as left, and a relieving letter is filed and emailed to them.",
)
s += steps(
    [
        "Open <b>People</b>, open the employee and press <b>Offboard…</b>",
        "Choose the <b>reason</b>: Resigned, Let go by the company, Contract ended, Retired or Other. "
        "If they resigned, you can add the date of their resignation; it is quoted in the letter.",
        "Pick the <b>last working day</b> and, if you like, a private note (never printed). Press <b>Record exit</b>.",
        "Until that day they show as <b>Leaving</b>. You can <b>Change</b> the day, <b>Preview letter</b>, or <b>Cancel exit</b> if they stay.",
        "On the last working day at 6 pm they are marked as <b>Left</b>, and the <b>relieving letter</b> goes to their personal email. "
        "A day already in the past takes effect within a minute.",
    ]
)
s += box(
    "Before the last day",
    [
        "■ Settle their reimbursements: the exit panel warns you about claims still waiting or unpaid.",
        "■ Collect company property (laptop, ID card, keys) and remove their access to company accounts yourself: "
        "Datadensity office only handles its own portal.",
        "■ Their last month's salary is pro-rated to the last working day in Payroll, and any tax still due for the year is "
        "deducted that month. Full and final settlement (leave encashment, gratuity) is done outside Datadensity office.",
    ],
    color=SOFT,
    edge=LINE,
)
s += table(
    ["Afterwards", "What happens"],
    [
        [
            "Their record",
            "Kept, with status <b>Left</b> and the date. People who left are listed last.",
        ],
        ["Their portal", "Read-only for 90 days after the last day, then closed."],
        [
            "The letter",
            "In their Drive folder. Download it again from their page; <b>Resend</b> if the email failed.",
        ],
    ],
    [0.25, 0.75],
)

# ---------------------------------------------------------------- 13 Payroll
s += section(
    14,
    "Payroll and TDS: paying salaries every month",
    "Once a month Datadensity office works out every employee's pay and the income tax (TDS) to deduct, "
    "under the new tax regime. You check it, approve it, pay it, and deposit the TDS. "
    "Everything is prepared for your CA to check.",
)
s += box(
    "Before the first month",
    [
        "■ Every employee needs a <b>monthly salary</b> and a <b>joining date</b> (People → open them → <b>Edit</b>).",
        "■ Someone who earned salary earlier this tax year (from 1 April) elsewhere, or whom you paid by hand: open them in People → "
        "<b>Earlier this tax year</b> → <b>Add</b> the salary and TDS. Their TDS then comes out right.",
        "■ Settings → HR → <b>Salary on payslips</b>: Basic 50% and HRA 20% unless you change them; the rest is Special allowance.",
    ],
    color=SOFT,
    edge=LINE,
)
s += steps(
    [
        "Open <b>HR → Payroll</b> and press <b>Start &lt;month&gt;</b>. The first time, choose the first month to pay. "
        "After that, months go one by one.",
        "Check each line: paid days, gross pay, TDS and net pay. Anyone left out is listed with the reason "
        "(for example, no joining date).",
        "Press <b>Edit</b> on a line to enter <b>unpaid leave</b> (whole or half days) or a <b>one-off amount</b> such as a bonus.",
        "Decide the TDS: <b>Hold as worked out</b> (usual), <b>Hold another amount</b>, or <b>Don't hold</b>. "
        "The last two need a short reason.",
        "Changed a salary or joining date meanwhile? Press <b>Recalculate</b>. What you entered is kept.",
        "Press <b>Approve</b>. Two expenses appear in Expenses: the net pay owed to staff, and the TDS owed to the government.",
        "Transfer the salaries from your bank, then press <b>Mark salaries paid</b>. Each employee gets their payslip by email, "
        "and it is saved in their Drive folder and in their portal.",
        "Deposit the TDS by the <b>7th of the next month</b> (30 April for March). Then press <b>Record challan</b> and enter "
        "the BSR code and challan number from the counterfoil.",
    ]
)
s += table(
    ["On every payslip", "What it means"],
    [
        ["<b>TDS held</b>", "Tax was deducted this month."],
        [
            "<b>No TDS due</b>",
            "No tax is due on the employee's salary for the year (for example, up to 12.75 lakh a year).",
        ],
        [
            "<b>TDS not held</b>",
            "Tax was due but you chose not to deduct it this month, with a reason. "
            "It is spread over the months that follow.",
        ],
    ],
    [0.25, 0.75],
)
s += box(
    "The TDS register",
    [
        "Payroll → <b>TDS register</b> shows, for the tax year, each employee's salary and TDS month by month: "
        "how much was worked out, how much was held, whether it was held or not and why, and the challan. "
        "Give it to your CA for the quarterly TDS return and the yearly Form 16 (now Form 130).",
    ],
)

# ---------------------------------------------------------------- 13
s += section(15, "Documents and Inbox: checking what arrived")
s += table(
    ["Screen", "What you'll see", "What to do"],
    [
        [
            "Inbox",
            "Each email Datadensity office received, under <b>Needs you</b>, <b>All</b> and <b>Ignored</b>. "
            "Opening one shows the message, what Datadensity office proposed and what it did.",
            "Open anything under <b>Needs you</b> and confirm or correct what Datadensity office proposed.",
        ],
        [
            "Documents",
            "Every file, under <b>All</b>, <b>Needs attention</b> and <b>Archived</b>.",
            "Open <b>Needs attention</b> items, check them and create the expense or invoice. "
            "Archive files you don't need.",
        ],
    ],
    [0.17, 0.43, 0.40],
)
s.append(
    P(
        "Emails that clearly aren't about money (newsletters, for example) are skipped automatically, "
        "so the Inbox stays focused.",
        small,
    )
)

# ---------------------------------------------------------------- 10
s += section(16, "Customers and vendors")
s += bullets(
    [
        "Open <b>Contacts</b> and switch between <b>Customers</b> (people who pay you) and <b>Vendors</b> (people you pay).",
        "Add one with the button at the top, or simply ask the Copilot.",
        "Fill in the <b>Tax ID</b> (GSTIN) and billing address of GST-registered customers, so they print correctly on their invoices.",
        "Opening a contact shows its details and its invoices or expenses.",
    ]
)

# ---------------------------------------------------------------- 11
s += section(
    17, "Approvals", "Approvals make sure a second look happens before anything becomes final."
)
s += bullets(
    [
        "Open <b>Approvals</b> to see what's <b>Waiting</b>. You can also view <b>Approved</b>, <b>Rejected</b> and <b>History</b>.",
        "Open a request, check the record, then press <b>Approve</b> or <b>Reject</b>. When rejecting, write a short reason so the other person knows what to fix.",
        "The Overview and the number next to Approvals in the menu tell you when something is waiting.",
    ]
)

# ---------------------------------------------------------------- 12
s += section(
    18,
    "Where your records are kept",
    "Your records belong to you. They are stored in your company's own Google account, not inside the app.",
)
s += table(
    ["What", "Where"],
    [
        [
            "Invoices, expenses, bank and cash accounts, employees, claims, customers, vendors",
            "A Google Sheet in your Google Drive. You can open it any time "
            "(Integrations → Finance spreadsheet) to view or print.",
        ],
        [
            "Bills, receipts, invoice PDFs",
            "Google Drive folders made by Datadensity office: <b>Customers</b> and <b>Vendors</b> "
            "(one folder per company), plus <b>Inbox</b>, <b>Miscellaneous expenses</b>, <b>Other documents</b> and <b>Backups</b>.",
        ],
        [
            "Employee documents, ID cards, joining and relieving letters, claim receipts, payslips",
            "The <b>HR</b> folder in Google Drive, one folder per employee.",
        ],
        [
            "Payroll: each month and each payslip",
            "The <b>PayrollRuns</b> and <b>Payslips</b> tabs of the Google Sheet.",
        ],
    ],
    [0.32, 0.68],
)
s += box(
    "Please don't edit the sheet by hand",
    [
        "Make changes in the app, not in the Google Sheet. The app keeps the sheet tidy and checks that nothing was changed "
        "by accident. Looking, sorting a copy, printing and downloading are all fine.",
    ],
)

# ---------------------------------------------------------------- 13
s += section(19, "Good habits")
s += bullets(
    [
        "<b>Read before approving.</b> Check the customer or vendor name, amounts, GST and dates.",
        "<b>Send documents the same day</b> you receive them. Forwarding takes ten seconds.",
        "<b>Mark invoices as sent</b> and <b>record payments</b> when money arrives, so “overdue” is always accurate.",
        "<b>Choose the right account</b> for every payment, and compare each bank account's passbook with the bank statement once a month.",
        "<b>Look at the Overview</b> once a day for anything that is waiting for you.",
        "<b>Keep company details up to date</b> in Settings (address, GSTIN, bank details), since they print on every invoice.",
    ]
)

# ---------------------------------------------------------------- 14
s += section(20, "When something looks wrong")
s += table(
    ["What you see", "What to do"],
    [
        [
            "The app is slow to open",
            "The first visit after a quiet spell takes up to a minute. Wait, then refresh the page.",
        ],
        [
            "“Datadensity office can't reach its server”",
            "Wait a minute and refresh. This happens briefly while the app is being updated.",
        ],
        [
            "The Speak button says voice doesn't work",
            "Open the app in Google Chrome or Microsoft Edge instead.",
        ],
        [
            "“The microphone is blocked”",
            "Click the microphone icon in Chrome's address bar, choose <b>Allow</b>, then try again.",
        ],
        [
            "An emailed bill didn't appear",
            "Check the subject contains <b>Invoice</b> or <b>Bill</b> and the file is attached. "
            "Wait 5 minutes. Still missing? Upload it in Documents.",
        ],
        [
            "The Copilot got something wrong",
            "Tell it what to change in your next message, or edit the draft before approving.",
        ],
        [
            "A payment went to the wrong account",
            "Open Banking, <b>Void</b> the entry, then record the payment again with the right account.",
        ],
        [
            "A balance doesn't match the bank",
            "Open the account's passbook and compare it line by line with the bank statement. "
            "Add missing bank charges or interest with <b>New entry</b>; void anything recorded twice.",
        ],
        [
            "An approved invoice has a mistake",
            "Use <b>Return to draft</b>, fix it and approve again. If it was already sent, "
            "cancel it and create a new one.",
        ],
        [
            "The welcome email wasn't sent",
            "Open the employee in People: it says why. Usually Gmail needs reconnecting with permission to send. "
            "Reconnect in Integrations, then press <b>Resend</b>.",
        ],
        [
            "An employee can't sign in to the portal",
            "Check they use the code on their ID card. If they forgot the PIN or it is locked, "
            "open them in People and press <b>PIN reset link</b>.",
        ],
        [
            "A claim email didn't reach the employee",
            "The claim is still approved or paid. Check Gmail is connected with permission to send (Integrations).",
        ],
        [
            "The relieving letter wasn't sent",
            "Open the employee in People: it says why. Reconnect Gmail in Integrations if asked, then press <b>Resend</b>.",
        ],
        [
            "Someone is leaving later or not at all",
            "Open them in People → <b>Change</b> the last day, or <b>Cancel exit</b>. Possible until that day.",
        ],
        [
            "Someone is missing from payroll",
            "The draft lists who is left out and why. Usually the salary or joining date is missing: "
            "add it in People, then press <b>Recalculate</b>.",
        ],
        [
            "A payslip email wasn't sent",
            "Open the month in Payroll: the line says <b>not sent</b>. Reconnect Gmail if needed, then press <b>resend</b>.",
        ],
        [
            "TDS looks too high one month",
            "Check whether TDS was not held in an earlier month, or a bonus was paid: each month catches up "
            "on the year's tax. The payslip editor shows the year so far and the tax for the year.",
        ],
        [
            "A new employee says the link doesn't work",
            "It expires after 24 hours and works once. Open them in People and press <b>New link</b>.",
        ],
        [
            "Anything else",
            "Send feedback from the account menu in the app (choose Problem, AI got it wrong, or Idea), or contact your team.",
        ],
    ],
    [0.36, 0.64],
)

# ---------------------------------------------------------------- summary
s += [
    PageBreak(),
    P("ONE-PAGE SUMMARY", kicker),
    P("Datadensity office in a minute", h1),
    Spacer(1, 6),
]
s += table(
    ["I want to…", "Do this"],
    [
        [
            "Bill a customer",
            "Copilot: “Create an invoice for &lt;customer&gt; for &lt;amount&gt; plus 18% GST” → <b>Create draft</b> → <b>Approve</b> → <b>Download PDF</b> → <b>Mark as sent</b>",
        ],
        [
            "Record a vendor bill",
            "Email it with <b>Invoice</b> in the subject (or upload in Documents) → open it → <b>Create expense</b> → <b>Approve</b>",
        ],
        ["Note a small expense", "Copilot: “Record 450 for a taxi today, paid”"],
        [
            "Record money received",
            "Open the invoice → <b>Record payment</b> → choose the account, or Copilot: “Received 25000 from ABC into HDFC”",
        ],
        ["Pay a bill", "Open the expense → <b>Paid from</b> → <b>Mark as paid</b>"],
        ["Move cash to or from the bank", "Banking → <b>Transfer</b>"],
        [
            "See bank and cash balances",
            "Banking, or the Overview, or Copilot: “What's our bank balance?”",
        ],
        [
            "See what's overdue",
            "Copilot: “Which invoices are overdue?” or Invoices → <b>Overdue</b>",
        ],
        ["See what I owe", "Copilot: “How much do we owe vendors?”"],
        ["Find an old email, chat or file", "Copilot: ask in your own words, e.g. “what did the landlord say about the deposit?”"],
        ["Make an old WhatsApp chat searchable", "Export chat on the phone → <b>Integrations → Company memory → Add a WhatsApp chat</b>"],
        [
            "Speak instead of type",
            "Copilot → <b>Speak</b> → talk → <b>Stop</b> → check → <b>Enter</b>",
        ],
        [
            "Onboard a new employee",
            "People → <b>Add employee</b> → <b>Copy link</b> → send it to them",
        ],
        [
            "Let an employee go",
            "People → open them → <b>Offboard…</b> → reason and last working day → <b>Record exit</b>",
        ],
        [
            "Pay salaries",
            "HR → Payroll → <b>Start &lt;month&gt;</b> → check → <b>Approve</b> → <b>Mark salaries paid</b> → later <b>Record challan</b>",
        ],
        ["See who had TDS held", "HR → Payroll → <b>TDS register</b>"],
        [
            "Pay back an employee",
            "HR → Reimbursements → open the claim → <b>Approve</b> → later <b>Mark as paid</b>",
        ],
        [
            "Help an employee who forgot their PIN",
            "People → open them → <b>PIN reset link</b> → send it to them",
        ],
        ["Approve something", "Approvals → open → <b>Approve</b> or <b>Reject</b>"],
        [
            "See all my records",
            "Integrations → open the Finance spreadsheet, or Google Drive → Datadensity office folders",
        ],
    ],
    [0.28, 0.72],
)
s += box(
    "Remember",
    [
        f"App: {ADDRESS} (Chrome or Edge)",
        "Datadensity office prepares, you decide. Check amounts before approving.",
    ],
)

doc.build(s)
print("written", OUT)
