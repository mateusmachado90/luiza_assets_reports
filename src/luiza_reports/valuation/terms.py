"""The contract terms of a fixed-income position, read from its ticker text (issue #12).

The owner writes them in `Ticker`, for example `Banco Teste Venc. 02/01/2031 125% CDI`. There is
no column for them on purpose: the text is already there, and a second copy could disagree.
Anything that isn't one of the four known formats is an error, never a guess.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

CDI_PERCENT, CDI_PLUS, IPCA_PLUS, FIXED = "cdi-percent", "cdi-plus", "ipca-plus", "fixed"
NUMBER = r"(\d+(?:[.,]\d+)?)"
YEARLY = r"(?:\s*a\.a\.?)?"
FORMATS = [  # Tried in this order, anchored at the end of the text.
    (IPCA_PLUS, rf"IPCA\s*\+\s*{NUMBER}\s*%{YEARLY}"),
    (CDI_PLUS, rf"CDI\s*\+\s*{NUMBER}\s*%{YEARLY}"),
    (CDI_PERCENT, rf"{NUMBER}\s*%\s*(?:do\s+)?CDI"),
    (FIXED, rf"{NUMBER}\s*%{YEARLY}(?:\s*prefixado)?"),
]
RATE_BEFORE = re.compile(r"\d\s*%")  # A second rate means a format we don't know.
INDEX_BEFORE = re.compile(r"(IPCA|CDI|SELIC|\+)\s*$", re.IGNORECASE)
MATURITY = re.compile(r"Venc\.?\s*(\d{2})/(\d{2})/(\d{4})", re.IGNORECASE)


class TermsError(ValueError):
    pass


@dataclass(frozen=True)
class Terms:
    kind: str
    rate: Decimal  # In percent as written: 125 for "125% CDI", 8.5 for "IPCA + 8,5%".
    maturity: date | None  # None for a position with daily liquidity.


def parse_terms(text):
    """The Terms of a ticker text. Raises TermsError, which never carries the text itself."""
    text = " ".join(text.split())
    maturity = None
    if match := MATURITY.search(text):
        try:
            maturity = date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            raise TermsError("The maturity date is not a real date.") from None
    for kind, pattern in FORMATS:
        found = re.search(rf"(?<![\d,.]){pattern}$", text, re.IGNORECASE)
        # "IPCA 8%" or "CDI 100%" are not a fixed rate: the index must not be left unread.
        before = text[: found.start()] if found else ""
        if found and not RATE_BEFORE.search(before) and not (kind == FIXED and INDEX_BEFORE.search(before)):
            return Terms(kind, Decimal(found[1].replace(",", ".")), maturity)
    raise TermsError("The rate is not in a known format (% CDI, CDI + %, IPCA + %, or a fixed %).")
