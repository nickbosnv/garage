"""Ανάγνωση και εμφάνιση αριθμών/ημερομηνιών. Εσωτερικά: λεπτά, χιλιοστά μονάδας, χλμ (όλα ακέραιοι)."""
import calendar
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation


class BadInput(ValueError):
    """Μήνυμα για τον χρήστη."""


def scaled(text, factor: int, what: str) -> int | None:
    """«1,789», «1.789», «1.234,56» -> ακέραιος × factor. Με κόμμα, οι τελείες είναι χιλιάδες."""
    raw = re.sub(r"[\s€]", "", str(text or ""))
    if not raw:
        return None
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,9}(\.\d{1,6})?", raw):
        raise BadInput(f"{what}: δεν είναι σωστός αριθμός.")
    try:
        return int((Decimal(raw) * factor).quantize(Decimal(1), ROUND_HALF_UP))
    except InvalidOperation:
        raise BadInput(f"{what}: δεν είναι σωστός αριθμός.") from None


def whole(text, what: str, top: int = 3_000_000) -> int | None:
    """Ακέραιος (χιλιόμετρα κ.λπ.): τελείες και κενά = χιλιάδες."""
    raw = re.sub(r"[\s.]", "", str(text or ""))
    if not raw:
        return None
    if not re.fullmatch(r"[0-9]{1,9}", raw) or int(raw) > top:
        raise BadInput(f"{what}: γράψε ακέραιο αριθμό έως {km(top)}.")
    return int(raw)


def day(text, what: str = "Ημερομηνία", future: bool = True) -> str | None:
    if not text:
        return None
    try:
        value = date.fromisoformat(str(text))
    except ValueError:
        raise BadInput(f"{what}: δεν είναι σωστή.") from None
    if not 1950 <= value.year <= 2100:
        raise BadInput(f"{what}: δεν είναι σωστή.")
    if not future and value > date.today():
        raise BadInput(f"{what}: είναι στο μέλλον.")
    return value.isoformat()


def add_months(start: date, months: int) -> date:
    index = start.year * 12 + start.month - 1 + months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(start.day, calendar.monthrange(year, month + 1)[1]))


def number(value, decimals: int = 0) -> str:
    text = f"{value:,.{decimals}f}"
    return text.replace(",", "·").replace(".", ",").replace("·", ".")


def eur(cents) -> str:
    return "–" if cents is None else number(cents / 100, 2) + " €"


def km(value) -> str:
    return "–" if value is None else number(value)


def milli(value, decimals: int = 2) -> str:
    return "–" if value is None else number(value / 1000, decimals)


def plain(value, factor: int, decimals: int) -> str:
    """Για πεδία φόρμας: χωρίς χιλιάδες, με κόμμα."""
    return "" if value is None else f"{value / factor:.{decimals}f}".replace(".", ",")


def gr_date(iso) -> str:
    return "–" if not iso else date.fromisoformat(iso).strftime("%d/%m/%Y")
