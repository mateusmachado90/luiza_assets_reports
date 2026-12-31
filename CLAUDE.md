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
- Fund come-cotas is a `Venda` of `RF-Fundo-DI` with total 0 and the tax in `IRRF`, marked
  `come-cotas` in `Descrição` (#24). `check-notes` compares it with the fund statement.
- A payout by the deposit insurance is marked `FGC` in `Descrição` (#81). Its `Data` is the day the money
  arrived, so `check-notes` accepts any other date in the note. `check-ledger` warns
  if an `RV-*` row has the mark, because FGC only covers fixed income.

## Visual style

- Dark neon: near-black background, violet, lime and cyan accents, red for redemptions,
  condensed Barlow titles. All images are 1080x1350 (4:5).
- The owner doesn't want "AI slop" in the posts: no generated or filler text, no slogans.
- Icons are SVG files, one each, in `report/icons/`; `uv run preview-icons` draws them all. `Classe` chooses a
  row's icon before the category does (`CLASS_ICONS` in `report/post.py`), so a new class
  in `config/asset_classes.json` may need an entry there, and the pie has one color per slice
  (`SERIES` in `report/charts.py`), so it needs a color when the classes outgrow it.
- The owner reviews visual changes: show a rendered preview from `output/` before asking
  for a merge. Check that long months still fit the image.

## Git

- Work on a branch and open a PR. The owner merges.
- Avoid opening several PRs whenever possible. Prefer one branch and one PR per piece of
  work, and add follow-up commits to it while it is open, instead of opening a new PR.
  Group related changes (for example a new column and the validation that reads it) in
  the same PR, and keep unrelated ones apart.
- Never stack PRs: always branch from an up-to-date `main` and target `main`. If a change
  truly depends on an unmerged PR, add it to that PR, or wait for the merge. Merging a
  stacked PR only updates its base branch, and leaves `main` without the change.
- Git has no stored HTTPS credentials here, so push with:

  ```bash
  git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push -u origin <branch>
  ```

## Current state

`sources/sheet.py` reads the ledger from the Google Sheet in the
`LUIZA_SHEET_URL` environment variable, through the Sheets API, as a service
account with read-only access (key file in `GOOGLE_APPLICATION_CREDENTIALS`).
It returns typed rows: dates, `Decimal` numbers, text or `None`.
`ledger/model.py` turns those rows into typed transactions and net
positions, and `ledger/validation.py` holds the checks of #4, #7,
#31 and #81. Validation reports and never corrects: a row that can't be used is left out
and listed as an error. `check-ledger` is the command that runs it.
`Categoria` is the instrument and decides pricing (`ledger/categories.py`; there is no
cash category: Caixinha is `RF-RDB`, assumed D+0, and Nu Reserva Imediata is `RF-Fundo-DI`). `Classe` is why the asset is
held, one per ticker (#47): blank cells inherit it, fixed income derives it, and the
names and facets are in `config/asset_classes.json`. A missing or unknown class is a
warning. Terminal output has counts and row numbers only; tickers and values go to
`output/ledger-validation.md`.

`valuation/` estimates CDB, Caixinha (`RF-RDB`) and Nu Reserva (`RF-Fundo-DI`) from the
terms in the ticker text (`terms.py`, `accrual.py`, `fixed_income.py`), before tax, and
`check-fixed-income` backtests the method on the ledger's own sale prices and the Caixinha statements.
On the days a statement covers, the Caixinha's value is its real gross balance. `valuation/caixinha.py` has its
interest per month, which only goes to private reports: the owner doesn't publish it. `market/data.py` fetches the CDI and the monthly IPCA (Banco Central) and the Ibovespa
(Yahoo, unofficial, refused if not daily). `market/tesouro.py` has the Tesouro Direto
prices, found by the ledger's bond name (type and maturity year). `market/cotahist.py` reads B3's
COTAHIST yearly files, with header and trailer checks, and `PriceBook` gives the
close on or before a date, joining renamed tickers. COTAHIST prices are not
adjusted for splits or bonus shares, so valuation uses `ledger/quantities.py`. `check-prices` checks them against the held
assets. Market data is public and can be fetched again, so its cache is in
`~/.cache/luiza-reports/` (`$XDG_CACHE_HOME`), not in `output/`.

`valuation/portfolio.py` values the whole portfolio on any day from real data only, leaving out
and listing what it can't price. `ledger/contributions.py` splits each month into the contribution and the rest (#55), and
`post-contribution` draws the two-slide post. Images are HTML templates (`report/templates/`, one
theme) rendered to PNG by Playwright. `metrics/returns.py` has the time-weighted return (the monthly
contribution is assumed on the first transaction day of the month) and the CDI, Ibovespa and IPCA
benchmarks. `report` draws the pie and the return chart (`report/charts.py`) into `output/`.
Its `--start` and `--end` (#85) take whole months only, so a period starts from a month-end value, before that month's
contribution. The chart's points are daily up to 12 calendar months and monthly past that, unless `--daily` or `--monthly`
is given. Both meet at month-ends. Daily runs list money in transit, which is never smoothed, in the private
report. `monthly-post` has none of these options, and is always monthly.
`monthly-post` (#74) reads the sheet and the notes folder once, and runs the checks, the report and the
post in order, passing the rows to each command's `run(args, rows)` (and `check-notes`' statements to
`report` and `check-fixed-income`, and `check-prices`' B3 prices to `report`, #83). A failed ledger, notes or events check stops it before the images.

Code is the `luiza_reports` package in `src/` (layout in the README): `sources/`,
`ledger/`, `market/`, `notes/`, `valuation/`, `metrics/`, `report/` and `cli/`.
Modules are named for what they hold, without a noun prefix, and
imported absolutely (`from luiza_reports.ledger.model import ...`). Commands are
console scripts named verb-first (`check-notes`, `check-ledger`), declared in
`pyproject.toml`. Paths of the repo come from `luiza_reports/paths.py`, and settings
from `luiza_reports/settings.py` (environment first, then
`~/.config/luiza-reports/env`).
Anything that can take more than a few seconds reports its progress with `luiza_reports/progress.py`, from
the slow function itself, with counts only (#71).

`check-notes` reads the PDF trading notes from the Google Drive
folder in `LUIZA_NOTES_DRIVE_URL` (`sources/drive.py`, same service
account, `drive.readonly`), or from a local copy in `LUIZA_NOTES_DIR`, with
deterministic parsers (`notes/`), and never with an LLM. A note that
fails its own printed totals is a parsing problem, never a ledger error. It also compares
Caixinha rows with the statements in that folder, preferably named `nubank-caixinha-extrato-YYYY.pdf`, where
any other name only warns because the content decides
(`notes/caixinha.py`, `notes/caixinha_check.py`), a manual request about every 6 months. Statements
have the owner's CPF and account in the header, which is never kept. `sources/notes.py` lets
`report` and `check-fixed-income` download only PDFs with `caixinha` in the name, or `extrato` without `fundo` (the monthly fund statements). The notes check
compares both directions and only alerts. Keep names and values out of its
terminal output: they belong in the private report, in the git-ignored
`output/` folder with everything else the tool generates. Ticker renames,
splits, bonus shares and exchanges (mergers and conversions, where the ledger keeps the old ticker, #2)
are public market data, tracked in `config/corporate_events.json`
with a source per entry (`ledger/events.py`). `ledger/quantities.py` rebuilds the units held
on a date from them, and `check-events` finds B3 events the file lacks. Each split says
whether the ledger was `ledger_adjusted` for it. Excluded files and acknowledged findings go in the private
config (`~/.config/luiza-reports/notes.json`), not in code.

Dependencies are declared in `pyproject.toml` and locked in `uv.lock`;
add new ones with `uv add` (`uv add --dev` for pytest, ruff and the like).

```bash
uv run ruff check && uv run pytest   # lint and offline tests, the same as CI
uv run check-ledger                  # validate the ledger
uv run check-fixed-income            # estimate CDB, Caixinha and Nu Reserva, and test the method
uv run check-notes                   # check the ledger against the trading notes
uv run refresh-market-data           # refresh the CDI and Ibovespa caches
uv run check-events                  # B3 splits and bonus shares missing from config/
uv run check-prices                  # B3 prices against the held assets (first run downloads ~100 MB a year)
uv run report                        # allocation pie and return chart from real data, in output/
uv run report --start 2029-01 --end 2029-06   # some months only; --daily or --monthly choose the points
uv run post-contribution             # monthly contribution post
uv run monthly-post                  # the monthly routine: the checks, then the pie, chart and post
uv run setup-renderer                # once per machine, only if Chromium lacks system libraries
LUIZA_LIVE_TEST=1 uv run pytest tests/test_live_sheet.py   # opt-in, real sheet
LUIZA_LIVE_TEST=1 uv run pytest tests/test_live_drive.py   # opt-in, real notes folder
```

Never write the sheet or notes folder URL or ID to any file in this folder,
tracked or ignored, or to issues, PRs or logs. The setup is in the README.
Tests never read the owner's settings: `tests/conftest.py` points them at a
temporary folder.
