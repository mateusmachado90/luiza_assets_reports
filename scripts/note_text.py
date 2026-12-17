"""Helpers to read values from the text of a note."""

import re
from datetime import datetime
from decimal import Decimal

NUMBER = re.compile(r"-?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?")
CENT = Decimal("0.01")


class ParseError(Exception):
    """A note could not be read. Messages are fixed text, never values from the note."""


def check(condition, message):
    if not condition:
        raise ParseError(message)


def find(pattern, text, what, flags=re.MULTILINE):
    found = re.search(pattern, text, flags)
    check(found, f"{what} not found")
    return found


def number(text):
    """Read a Brazilian number: dots group thousands and the comma marks decimals."""
    text = text.replace("R$", "").replace(" ", "")
    check(NUMBER.fullmatch(text), "invalid number")
    return Decimal(text.replace(".", "").replace(",", "."))


def dot_number(text):
    """Read the numbers that some layouts print with a decimal point, like 5.12345."""
    return Decimal(text) if re.fullmatch(r"\d+\.\d+", text) else number(text)


def optional_number(text):
    return Decimal(0) if text == "-" else number(text)


def day(text):
    try:
        return datetime.strptime(text, "%d/%m/%Y").date()
    except ValueError:
        raise ParseError("invalid date") from None
