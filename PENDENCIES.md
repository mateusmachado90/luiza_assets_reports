# Pendencies

Open data issues that affect report accuracy. Remove an item, or move it to
"Resolved", once it is settled.

Last reviewed: 2026-12-10, against the spreadsheet export of that date.

## P1. Open positions in tickers that stopped trading

**Status:** open. The owner still needs to find out what happened to them.

The ledger shows these positions as open, with no sale or conversion recorded,
but they have no current market price.

| Ticker | Qty in ledger | Evidence (B3 COTAHIST 2026, up to 2026-12-09) | Possible successor (unverified) |
|---|---|---|---|
| `CPLE6` | 14 | No trades in 2026 | `CPLE3`, which is trading |
| `CESP6` | 3 | No trades in 2026 | `AURE3`, which is trading |
| `ENAT3` | 1 | No trades in 2026 | `BRAV3`, which is trading |
| `BPAN4` | 1 | Last traded 2026-01-23 | Unknown |

**Hypotheses:**

- **Forced sale after delisting (owner's working assumption).** The ledger needs
  a `Venda` row for each one, like the `JBSS3` row of 2025-10-17.
- **Conversion into the successor ticker.** The ledger needs the converted
  quantity. The successors above are from memory and have not been checked
  against B3 records.

**To resolve:** check the broker or B3 statements for each ticker, then record
the sale or conversion with its date, quantity and amount.

**Impact:**

- `CPLE6` is the largest: about R$ 210 if it converted 1:1 into `CPLE3` at the
  2026-12-09 close of R$ 14.98. The 1:1 ratio is an assumption.
- Recorded sales would also change the income implied by the ledger.

**Proposed handling until resolved:** leave these positions out of portfolio
value and list them in the validation report. This is correct if they were sold
and the proceeds were reinvested, and understates value if they were converted.

## P2. Bonus shares missing from the spreadsheet

**Status:** open. The owner confirmed the bonuses are missing from the sheet.

Splits such as `BBAS3` and `RBVA11` are already adjusted in the ledger. These
bonus events are not.

| Ticker | Qty in ledger | Event date and factor | Estimated qty |
|---|---|---|---|
| `CGRA4` | 1 | 2025-12-23 ×1.164 | 1.16 |
| `CMIG3` | 5 | 2024-04-30 ×1.300 | 5.30 |
| `EGIE3` | 2 | 2025-11-27 ×1.400 | 2.40 |
| `GGBR3` | 20 | 2023-03-22 ×1.050, 2024-04-18 ×1.200 | 21.84 |
| `GOAU4` | 20 | 2025-12-19 ×1.333 | 26.67 |
| `ITSA4` | 14 | 2021-12-21 ×1.050, 2022-11-11 ×1.100, 2023-11-28 ×1.050, 2024-12-03 ×1.050, 2025-12-19 ×1.020 | 15.99 |
| `ROMI3` | 22 | 2022-10-03 ×1.100, 2023-04-04 ×1.100, 2024-04-02 ×1.050 | 22.52 |
| `TRIS3` | 10 | 2025-12-15 ×1.300 | 10.90 |
| `VBBR3` | 2 | 2025-11-26 ×1.071 | 2.14 |

Unclear: `SLCE3` (4 in ledger, 2026-01-02 ×1.125, estimated 4.25). The price
comparison could not tell whether the ledger already includes this event.

**Caveats:**

- Factors come from Yahoo Finance. Only the `ITSA4` event of 2025-12-19 has been
  matched against B3 data.
- Estimated quantities apply each factor only to lots bought before the event.
- Fractions are not rounded. Brokers normally keep whole shares and pay
  fractions in cash, so real quantities should be lower.

**To resolve:**

1. Confirm factors and dates against B3 corporate-action data.
2. Decide where the events are recorded: as rows in the spreadsheet, or in a
   corporate-actions file in this tool.
3. Compare the resulting quantities with the broker or B3 position.

**Impact:** about R$ 170 of portfolio value is missing, before rounding to whole
shares.
