"""The ledger's categories: the instrument of a row, which decides how it is priced."""

RDB = "RF-RDB"  # Caixinha. Assumed to have D+0 liquidity: the owner holds no other RDB.
DI_FUND = "RF-Fundo-DI"  # Nu Reserva Imediata, a DI-referenced fund. Closed, kept for the history.
RESERVE = {RDB, DI_FUND}  # Only totals matter: quantity and price are optional. Accrued at the CDI.
CATEGORIES = {
    "RV-Ações", "RV-FII", "RV-ETF", "RV-BDR", "RV-FI-Infra",
    "RF-CDB", "RF-NTN-B", "RF-LTN", RDB, DI_FUND,
}  # fmt: skip
