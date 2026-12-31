"""Brazilian Portuguese formats for the deliverables."""

MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro"]  # fmt: skip


def brl(value):
    text = f"{abs(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("−R$ " if value < 0 else "R$ ") + text


def pct(value, signed=False):
    text = f"{value:+.1f}" if signed else f"{value:.1f}"
    return text.replace(".", ",") + "%"


def month_year(day):
    return f"{MONTHS[day.month - 1][:3]}/{day.year}"


def long_date(day):
    return f"{day.day} de {MONTHS[day.month - 1]} de {day.year}"
