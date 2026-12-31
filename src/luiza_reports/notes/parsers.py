"""Turn note files into trades, with no guessing.

A file becomes trades only if its layout is known and its numbers match the
totals printed on it. Anything else is reported as a problem, so that a parsing
error never shows up as an error in the ledger.
"""

import io
import logging

import pdfplumber
from pdfplumber.utils import dedupe_chars, extract_text

from luiza_reports.notes.caixinha import is_statement, merge_statements, parse_statement
from luiza_reports.notes.equity import parse_equity
from luiza_reports.notes.fixed_income import parse_nu_cdb, parse_treasury, parse_xp_cdb
from luiza_reports.notes.funds import parse_fund_note, parse_fund_statement
from luiza_reports.notes.text import ParseError
from luiza_reports.notes.types import Scan

# pdfminer logs font warnings and can quote document content in them.
logging.getLogger("pdfminer").setLevel(logging.CRITICAL)

# Text that identifies each layout, most specific first.
LAYOUTS = (
    # Nubank renamed the fund statement. The title depends on when the PDF was issued, not on
    # the month it covers, so a folder can hold both. The content is the same.
    (("Extrato de Fundos",), parse_fund_statement),
    (("Extrato de Movimentações de Fundos",), parse_fund_statement),
    (("Nota de Negociação de Fundos de",), parse_fund_note),
    (("Nota de negociação de títulos", "XP Investimentos"), parse_xp_cdb),
    (("Públicos e Privados", "Nota de Local Emissor"), parse_nu_cdb),
    (("Tesouro Direto", "protocolo"), parse_treasury),
    (("C/V", "Líquido para"), parse_equity),
)


class IndexedChars(list):
    """The characters of a page, with a direct index().

    dedupe_chars puts the characters back in order with chars.index, which in a plain list compares each
    one with all those before it. On a Caixinha statement that took most of the reading time (#83).
    """

    def __init__(self, chars):
        super().__init__(chars)
        self.positions = {id(char): n for n, char in enumerate(self)}

    def index(self, char):
        return self.positions[id(char)]


def page_text(page):
    # Nu's older PDFs draw bold text twice, which would double every character.
    return extract_text(dedupe_chars(IndexedChars(page.chars)))


def extract_pages(data):
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = [page_text(page) for page in pdf.pages]
    except Exception:
        raise ParseError("PDF could not be opened (damaged or password-protected)") from None
    if not any(page.strip() for page in pages):
        raise ParseError("PDF has no text layer")
    return pages


def parse_pages(pages, source):
    text = "\n".join(pages)
    for markers, parser in LAYOUTS:
        if all(marker in text for marker in markers):
            return parser(pages, source)
    raise ParseError("unknown layout")


def scan_files(files, is_excluded=lambda name: False):
    scan, seen = Scan(), {}
    for file in files:
        if is_excluded(file.name):
            scan.excluded.append(file.name)
            continue
        if not file.readable:
            scan.not_read.append(file.name)
            continue
        is_pdf = file.name.lower().endswith(".pdf")
        try:
            data = file.read()
        except OSError:
            scan.problems.append((file.name, "file could not be read"))
            continue
        if not is_pdf and not data.startswith(b"%PDF"):
            scan.not_read.append(file.name)
            continue
        scan.pdfs += 1
        try:
            pages = extract_pages(data)
            if is_statement(pages):
                scan.statements.append(parse_statement(pages, file.name))
                continue
            notes = parse_pages(pages, file.name)
        except ParseError as error:
            scan.problems.append((file.name, str(error)))
            continue
        except Exception as error:  # One bad file must not hide the result of the others.
            scan.problems.append((file.name, f"unexpected content ({type(error).__name__})"))
            continue
        for note in notes:
            content = sorted(
                (trade.day, trade.side, trade.quantity, trade.gross, trade.net)
                for trade in note.trades
            )
            if note.identity not in seen:
                seen[note.identity] = content
                scan.notes.append(note)
            elif seen[note.identity] == content:
                scan.duplicates.append(file.name)
            else:
                scan.problems.append((file.name, "conflicts with another copy of the same note"))
    try:
        scan.balances = merge_statements(scan.statements)
    except ParseError as error:
        scan.problems.append(("Caixinha statements", str(error)))
    return scan
