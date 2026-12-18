"""The ledger's categories: the instrument of a row, which decides how it is priced."""

RDB = "RF-RDB"  # Caixinha. Assumed to have D+0 liquidity: the owner holds no other RDB.
CDI_FUND = "RF-Fundo-CDI"  # Nu Reserva Imediata, a CDI-referenced fund. Closed, kept for the history.
RESERVE = {RDB, CDI_FUND}  # Only totals matter: quantity and price are optional. Accrued at the CDI.
CATEGORIES = {
    "RV-Ações", "RV-FII", "RV-ETF", "RV-BDR", "RV-FI-Infra",
    "RF-CDB", "RF-NTN-B", "RF-LTN", RDB, CDI_FUND,
}  # fmt: skip
