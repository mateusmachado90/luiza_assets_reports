# Luiza Assets Reports

Backend-only Python tool that reads an investment spreadsheet and generates
monthly performance reports as PNG images or HTML for Instagram.

The plan, decisions and work order are in the roadmap, issue #18. Read it first,
then the issue you're working on. Each issue lists its context and dependencies.

## Rules

- **This repo is public.** Never commit or post real ledger data, balances,
  snapshots, generated reports or credentials. This also applies to issues and
  PRs. Tests use synthetic data only.
- `temp/` is ignored and holds the owner's private exports and reference posts.
  It exists only on the owner's machine. Read from it locally, and never copy
  its contents into tracked files.
- Code, comments and discussion are in English. Report deliverables are in
  Brazilian Portuguese, with formats like `R$ 1.234,56`.
- The owner wants minimal manual work. Prefer deriving or fetching data over
  adding monthly input steps.
- Never correct ledger data silently. Report problems in the validation output.
- Register every new pendency as a GitHub issue, and link it from #18.

## Domain

- The owner contributes a fixed R$ 200 per month and reinvests all income.
- The ledger has no contributions column. Sales have negative quantity and total.
- Portfolio return doesn't need dividend data, because reinvested income is
  already visible as purchases.
- FII subscriptions have no trading note. The owner marks them with
  `subscrição` in `Descrição`.

## Git

- Work on a branch and open a PR. The owner merges.
- Git has no stored HTTPS credentials here, so push with:

  ```bash
  git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push -u origin <branch>
  ```

## Current state

`scripts/ledger_source.py` reads the ledger from the Google Sheet in the
`LUIZA_SHEET_URL` environment variable, through the Sheets API, as a service
account with read-only access (key file in `GOOGLE_APPLICATION_CREDENTIALS`).
It returns typed rows: dates, `Decimal` numbers, text or `None`.
`scripts/ledger_summary.py` is a temporary proof of concept that prints totals
from it.

`scripts/ledger_model.py` turns those rows into typed transactions and net
positions, and `scripts/ledger_validation.py` holds the checks of #4, #7 and
#31. Validation reports and never corrects: a row that can't be used is left out
and listed as an error. `scripts/check_ledger.py` is the command that runs it.
Terminal output has counts and row numbers only; tickers and values go to
`output/ledger-validation.md`.

`scripts/market_data.py` fetches the CDI (Banco Central) and the Ibovespa (Yahoo,
unofficial, refused if not daily). `scripts/market_cotahist.py` reads B3's
COTAHIST yearly files, with header and trailer checks, and `PriceBook` gives the
close on or before a date, joining renamed tickers. COTAHIST prices are not
split-adjusted (#11). `scripts/check_prices.py` checks them against the held
assets. Market data is public and can be fetched again, so its cache is in
`~/.cache/luiza-reports/` (`$XDG_CACHE_HOME`), not in `output/`.

`scripts/rough_report.py` and `scripts/report_charts.py` are a throwaway
prototype of the allocation pie and the return chart, with approximate values
and the shortcuts listed in #42. Not for publishing. The real pipeline still
needs corporate actions (#11), CDB and cash estimates (#12), valuation (#13),
returns (#14) and rendering (#15).

Scripts are flat modules until #6 sets up the package. Commands are named
verb-first (`check_notes.py`, `check_ledger.py`), and their modules share a noun
prefix (`note_*`, `ledger_*`, `market_*`).

`scripts/check_notes.py` reads the PDF trading notes from the Google Drive
folder in `LUIZA_NOTES_DRIVE_URL` (`scripts/note_drive.py`, same service
account, `drive.readonly`), or from a local copy in `LUIZA_NOTES_DIR`, with
deterministic parsers (`scripts/note_*.py`), and never with an LLM. A note that
fails its own printed totals is a parsing problem, never a ledger error. It
compares both directions and only alerts. Keep names and values out of its
terminal output: they belong in the private report, in the git-ignored
`output/` folder with everything else the tool generates. Ticker renames and
splits are public market data, tracked in `config/corporate_actions.json` with
a source per entry. Excluded files and acknowledged findings go in the private
config (`~/.config/luiza-reports/notes.json`), not in code.

Dependencies are declared in `pyproject.toml` and locked in `uv.lock`;
add new ones with `uv add`.

```bash
uv run scripts/ledger_summary.py
uv run scripts/check_ledger.py   # validate the ledger
uv run scripts/check_notes.py    # check the ledger against the trading notes
uv run scripts/market_data.py    # refresh the CDI and Ibovespa caches
uv run scripts/check_prices.py   # B3 prices against the held assets (first run downloads ~100 MB a year)
uv run scripts/rough_report.py   # prototype charts, written to output/
uv run python -m unittest discover tests
LUIZA_LIVE_TEST=1 uv run python -m unittest tests.test_live_sheet  # opt-in, real sheet
LUIZA_LIVE_TEST=1 uv run python -m unittest tests.test_live_drive  # opt-in, real notes folder
```

Never write the sheet or notes folder URL or ID to any file in this folder,
tracked or ignored, or to issues, PRs or logs. The setup is in the README.

Issue #6 sets up the project and replaces this section with real commands.
