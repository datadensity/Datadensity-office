"""The E-ID card: a PNG the size of a bank card at 300 dpi (D-048).

Drawn with Pillow and the bundled Roboto font, so it looks the same on every
server. Square corners, black and white with the orange accent of the app.
"""

import io
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, HEIGHT = 1011, 638  # 85.6 x 54 mm at 300 dpi
FONT = Path(__file__).parent / "assets" / "Roboto.ttf"
BLACK = (17, 17, 17)
INK = (33, 33, 33)
MUTED = (110, 110, 110)
LINE = (220, 220, 220)
ORANGE = (232, 89, 12)
WHITE = (255, 255, 255)
# Photos are at most 5 MB as files; refuse anything that decodes to more pixels.
MAX_PHOTO_PIXELS = 40_000_000


class UnreadablePhoto(ValueError):
    pass


@dataclass(frozen=True)
class CardDetails:
    organization: str
    name: str
    designation: str
    employee_code: str
    department: str | None = None
    joining_date: date | None = None
    blood_group: str | None = None
    emergency_phone: str | None = None


@cache
def _font(size: int, weight: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONT), size)
    axes = {a["name"]: a for a in font.get_variation_axes()}
    values = []
    for name in (n.decode() if isinstance(n, bytes) else n for n in axes):
        values.append(weight if name.lower() in ("weight", "wght") else 100)
    font.set_variation_by_axes(values)
    return font


def _fit(draw: ImageDraw.ImageDraw, text: str, width: int, size: int, weight: int, least: int):
    """The largest font (down to `least`) that fits `text` in `width`; cut with … if none."""
    for s in range(size, least - 1, -2):
        font = _font(s, weight)
        if draw.textlength(text, font=font) <= width:
            return text, font
    font = _font(least, weight)
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "…", font


# Only what phones and cameras produce. Never TIFF: it keeps Pillow's ImageMath
# advisory (GHSA-rr9w-vmjp-9cg9, docs/security.md) out of reach.
PHOTO_FORMATS = ("JPEG", "PNG", "WEBP")


def check_photo(content: bytes) -> None:
    """Raises UnreadablePhoto unless `content` is an image Pillow can draw."""
    _open_photo(content)


def _open_photo(content: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(content), formats=PHOTO_FORMATS) as probe:
            if probe.width * probe.height > MAX_PHOTO_PIXELS:
                raise UnreadablePhoto("The photo is too large. Use a smaller one.")
            probe.load()
            photo = ImageOps.exif_transpose(probe).convert("RGB")
    except UnreadablePhoto:
        raise
    except Exception as exc:  # Pillow raises many kinds for a broken file
        raise UnreadablePhoto("The photo couldn't be read. Use a JPEG or PNG.") from exc
    return photo


def _phone(value: str | None) -> str | None:
    """'+919876543210' -> '+91 98765 43210'."""
    if value and value.startswith("+91") and len(value) == 13:
        return f"+91 {value[3:8]} {value[8:]}"
    return value


def _initials(name: str) -> str:
    parts = [p for p in name.split() if p[:1].isalpha()]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def render(card: CardDetails, photo: bytes | None) -> bytes:
    image = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)

    # Header band with the organisation's name.
    draw.rectangle((0, 0, WIDTH, 132), fill=BLACK)
    org, font = _fit(draw, card.organization, WIDTH - 96, 44, 700, 26)
    draw.text((48, 34), org, font=font, fill=WHITE)
    draw.text((48, 92), "EMPLOYEE IDENTITY CARD", font=_font(18, 600), fill=ORANGE)
    draw.rectangle((0, 132, WIDTH, 140), fill=ORANGE)

    # Photo: 3:4, cropped to fill the frame.
    box = (48, 176, 48 + 246, 176 + 328)
    if photo:
        picture = ImageOps.fit(
            _open_photo(photo), (box[2] - box[0], box[3] - box[1]), Image.Resampling.LANCZOS
        )
        image.paste(picture, box[:2])
    else:
        draw.rectangle(box, fill=(240, 240, 240))
        initials = _initials(card.name)
        f = _font(96, 600)
        w = draw.textlength(initials, font=f)
        draw.text(((box[0] + box[2] - w) / 2, box[1] + 110), initials, font=f, fill=MUTED)
    draw.rectangle(box, outline=LINE, width=2)

    # Name, role and the details.
    x, right = 340, WIDTH - 48
    name, f = _fit(draw, card.name, right - x, 46, 700, 28)
    draw.text((x, 176), name, font=f, fill=INK)
    role = card.designation + (f" · {card.department}" if card.department else "")
    role, f = _fit(draw, role, right - x, 26, 400, 18)
    draw.text((x, 238), role, font=f, fill=MUTED)

    draw.text((x, 300), "EMPLOYEE CODE", font=_font(16, 600), fill=MUTED)
    draw.text((x, 322), card.employee_code, font=_font(44, 700), fill=ORANGE)

    details = [
        ("JOINED", card.joining_date.strftime("%d %b %Y") if card.joining_date else None),
        ("BLOOD GROUP", card.blood_group),
        ("EMERGENCY", _phone(card.emergency_phone)),
    ]
    shown = [(label, value) for label, value in details if value]
    column = (right - x) // max(len(shown), 1)
    for i, (label, value) in enumerate(shown):
        cx = x + i * column
        draw.text((cx, 410), label, font=_font(16, 600), fill=MUTED)
        text, f = _fit(draw, value, column - 16, 26, 500, 18)
        draw.text((cx, 434), text, font=f, fill=INK)

    # Footer.
    draw.line((48, 530, right, 530), fill=LINE, width=2)
    footer, f = _fit(
        draw, f"If found, please return to {card.organization}.", right - 48, 18, 400, 14
    )
    draw.text((48, 552), footer, font=f, fill=MUTED)
    draw.rectangle((0, HEIGHT - 14, WIDTH, HEIGHT), fill=ORANGE)

    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True, dpi=(300, 300))
    return out.getvalue()
