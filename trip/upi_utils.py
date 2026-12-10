"""
UPI helpers: validate a UPI ID (VPA), build a upi://pay deep link, draw a QR code.

Pure functions with no Django imports, so they are easy to unit-test.
The QR drawing needs the optional `qrcode` package (pure Python, no Pillow);
without it qr_svg() returns None and the pages simply show the link and no QR.
"""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import quote


class UpiError(ValueError):
    """A user-facing validation problem (the message is safe to show)."""


# name@bank - letters, digits, dot, dash, underscore before the @; letters/digits after.
_VPA_RE = re.compile(r"^[a-z0-9][a-z0-9._\-]{0,63}@[a-z][a-z0-9]{1,31}$")
_NOTE_BAD = re.compile(r"[^A-Za-z0-9 .,\-_/()#:]")


def clean_vpa(raw):
    """Return the UPI ID normalised to lower case, or raise UpiError."""
    vpa = (raw or "").strip().lower()
    if not _VPA_RE.match(vpa):
        raise UpiError("That doesn't look like a UPI ID. It should look like name@bank, e.g. ravi@okicici.")
    return vpa


def format_amount(amount):
    try:
        value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise UpiError("Invalid amount.")
    if not value.is_finite() or value <= 0:
        raise UpiError("The amount must be more than zero.")
    return format(value, "f")


def build_upi_link(vpa, payee_name, amount, note=""):
    """upi://pay?pa=<vpa>&pn=<name>&am=<amount>&cu=INR&tn=<note>"""
    vpa = clean_vpa(vpa)
    name = _NOTE_BAD.sub("", (payee_name or "").strip())[:50] or vpa.split("@")[0]
    note = re.sub(r"\s+", " ", _NOTE_BAD.sub(" ", note or "")).strip()[:50]
    parts = [
        ("pa", vpa),
        ("pn", name),
        ("am", format_amount(amount)),
        ("cu", "INR"),
    ]
    if note:
        parts.append(("tn", note))
    return "upi://pay?" + "&".join(f"{k}={quote(v, safe='@')}" for k, v in parts)


def qr_svg(data):
    """The QR code for `data` as an SVG string, or None if `qrcode` isn't installed."""
    try:
        import qrcode
        from qrcode.image.svg import SvgPathImage
    except ImportError:
        return None
    img = qrcode.make(data, image_factory=SvgPathImage, box_size=10, border=2)
    return img.to_string(encoding="unicode")
