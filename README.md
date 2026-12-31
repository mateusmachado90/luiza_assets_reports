# luiza_assets_reports
Generates performance reports on a specific investment portfolio: https://www.instagram.com/luiza_assets

## Requirements

- Linux or macOS, with `bash`, `curl` and `git`. On Windows, use WSL.
- A Google account that can use Google Cloud. The free tier is enough.
- Access to the ledger spreadsheet and to the trading notes folder in Google
  Drive, to share them with the service account.

## Setup

### 1. Get the code

```bash
git clone https://github.com/mateusmachado90/luiza_assets_reports.git
cd luiza_assets_reports
```

### 2. Install uv

The project uses [uv](https://docs.astral.sh/uv/) to manage Python and its
dependencies. `pyproject.toml` lists the dependencies, and `uv.lock` pins their
exact versions. Install uv once per machine:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

You don't need to install anything else, not even Python. The first `uv run`
uses Python 3.14 or newer if it's installed, or downloads it otherwise. It then
creates a `.venv` folder in the project with the locked versions. Later runs
keep it in sync with `uv.lock` automatically.

The images are drawn by headless Chromium. The first `report` or `post-contribution` downloads it
by itself. Some Linux systems also lack libraries it needs, and then the command says so. Install
them once, without `sudo` in front (it asks for your password):

```bash
uv run setup-renderer
```

### 3. Get a service account key

The ledger and the trading notes stay private. The tool reads them as a Google
service account with read-only access:

1. In the Google Cloud console, create a project, enable the Google Sheets API
   and the Google Drive API, and create a service account. It needs no roles.
2. Create a JSON key for the service account and save it outside this repo:

   ```bash
   mkdir -p ~/.config/luiza-reports
   mv ~/Downloads/<key file>.json ~/.config/luiza-reports/service-account.json
   chmod 600 ~/.config/luiza-reports/service-account.json
   ```

3. In the spreadsheet, click Share and add the service account's email, found in
   the key file as `client_email`, as a viewer. General access can then be set
   to "Restricted".

### 4. Configure the tool

The ledger's Google Sheets URL is private and must never be stored in this
repo, not even in an ignored file. Keep it with the key path in a file in your
home folder. The tool reads `~/.config/luiza-reports/env` by itself, and an
environment variable of the same name overrides it for one run.
`config/env.example` lists the names:

```bash
nano ~/.config/luiza-reports/env
chmod 600 ~/.config/luiza-reports/env
```

Open the ledger tab in the browser, copy the full URL, including `gid`, and put
it in that file, keeping the quotes:

```bash
export LUIZA_SHEET_URL="<URL of the ledger tab>"
export GOOGLE_APPLICATION_CREDENTIALS="$HOME/.config/luiza-reports/service-account.json"
```

Load it in every new terminal by adding this line to `~/.bashrc`:

```bash
. ~/.config/luiza-reports/env
```

### 5. Share the trading notes folder (optional)

The note checker reads the broker's trading notes (PDFs) from a Google Drive
folder, with the same service account and the `drive.readonly` scope:

1. Check that the Google Drive API is enabled in the service account's project
   (APIs & Services → Library → Google Drive API → Enable).
2. In Google Drive, share the top folder of the notes with the service
   account's email as a **Viewer**, without notifying. Subfolders are included.
   Folders in shared drives work too.
3. Open the folder in the browser and add its URL to the same env file. Like
   the sheet URL, it must never be stored in this repo:

   ```bash
   export LUIZA_NOTES_DRIVE_URL="<URL of the notes folder>"
   ```

The folder is only read. Subfolders and file names don't matter. Shortcuts and
Google Docs or Sheets in the folder are listed as not read.

To check a local copy of the folder instead, leave `LUIZA_NOTES_DRIVE_URL`
unset and set `LUIZA_NOTES_DIR` to the copy's path, outside this repo or in
`temp/`. When both are set, Drive is used. The checker's first line says which
source it read.

## Usage

```bash
uv run check-ledger                       # validate the ledger
uv run check-fixed-income                 # estimate CDB, Caixinha and Nu Reserva, and test the method
uv run check-notes                        # check the sheet against the notes
uv run check-notes --notes-only           # only test that the notes can be read
uv run refresh-market-data                # refresh the CDI and Ibovespa caches
uv run check-prices                       # check B3 prices for the held assets
uv run check-events                       # B3 splits and bonus shares missing from config/
uv run report                             # allocation pie and return chart from real data, in output/
uv run report --start 2029-01 --end 2029-06   # the same for some months only (see below)
uv run report --daily                     # a point per trading day in the return chart, or --monthly
uv run post-contribution                  # the monthly contribution post, two images in output/
uv run monthly-post                       # every check the post needs, then all the images (see below)
uv run setup-renderer                     # once, if Chromium lacks system libraries
uv run preview-icons                      # every icon on one image, to review edits
```

Each command is a console script of the `luiza_reports` package, so `uv run` also
installs the package and its locked dependencies on first use.

Slow steps say what they are doing, with a count and the seconds on a terminal, and one line per step in a
file or pipe. The first run of a day is the slowest, because B3's file of the year (about 100 MB) and the
Tesouro prices are downloaded again. The first run ever downloads every year since the first transaction.

### Development

One command installs everything, lints and runs the offline tests. It needs no
credentials, no network and no private data:

```bash
uv run ruff check && uv run pytest
```

The same two checks run in CI (`.github/workflows/ci.yml`) for every pull request.
The two live checks are skipped unless asked for:

```bash
LUIZA_LIVE_TEST=1 uv run pytest tests/test_live_sheet.py   # check the real sheet
LUIZA_LIVE_TEST=1 uv run pytest tests/test_live_drive.py   # read the real notes folder
```

The code is in `src/luiza_reports/`:

| Package | Holds |
|---|---|
| `sources/` | Access to the Google Sheet (`sheet.py`), the Drive folder (`drive.py`) and the notes folder, wherever it is (`notes.py`) |
| `ledger/` | Typed transactions and positions (`model.py`), validation (`validation.py`) |
| `market/` | CDI, Ibovespa and B3 prices, and their cache |
| `notes/` | Reading the trading notes and the Caixinha statements, and comparing them with the ledger |
| `valuation/` | The portfolio's value on any day, the fixed income estimates, and the Caixinha's interest |
| `metrics/` | Time-weighted return and benchmarks |
| `report/` | The post and chart content, their HTML templates and PNG rendering, and the bundled font (Barlow Condensed, OFL) |
| `cli/` | The commands, and `monthly-post`, which runs them in order |

Tests are in `tests/`, with synthetic data only.

The live sheet check compares every cell the tool reads with the text the sheet
displays. It prints only row numbers, column names and counts. The live Drive
check downloads every file in the notes folder and, if `LUIZA_NOTES_DIR` is
also set, checks that the local copy has the same contents. It prints only
counts.

### Validating the ledger

`ledger/model.py` turns the sheet's rows into typed transactions (`Decimal` money,
sales negative, blank fees and IRRF as zero) and net positions per ticker. It takes
plain rows, so it doesn't depend on where they come from. `check-ledger` runs
the checks of issues #4, #7, #31 and #81. It only reports: **nothing is corrected**, and a
row that can't be used is left out and listed as an error.

- Errors (row left out): blank date, operation, ticker or total; unknown operation or
  category; blank quantity (except in `RF-RDB` and `RF-Fundo-DI` rows); a sale that isn't negative, or
  a purchase that isn't positive.
- Warnings: blank category taken from the ticker's other rows; a ticker with two
  categories; rows out of date order (sorted by date, keeping the sheet's order within
  a day); dates on weekends (B3 holidays are not known); identical rows; totals that
  differ from quantity × price and fees by more than one cent, or that leave out the
  IRRF; totals with digits below one cent; positions that went below zero; positions
  still open after the maturity date in the ticker text; `RV-*` rows with the word `FGC` in
  `Descrição`, because the deposit insurance only covers fixed income.
- The terminal shows counts, row numbers and column names. Tickers and values go to
  `output/ledger-validation.md`. Exit status: 0 clean, 1 warnings, 2 errors.

### Categories

`Categoria` is the instrument. `RV-*` is equity (`Ações`, `FII`, `ETF`, `BDR`, `FI-Infra`)
and `RF-*` is fixed income: `CDB`, `NTN-B`, `LTN`, `RDB` and `Fundo-DI`. There is no cash
category: the reserve is fixed income that happens to have liquidity.

- `RF-RDB` is Caixinha. The tool assumes every RDB has D+0 liquidity, because it is the only
  RDB held.
- `RF-Fundo-DI` is Nu Reserva Imediata, a DI-referenced fund, closed and kept for the history.
- Both need only the total: quantity and price are optional.
- `CX-Fundo-CDI` was retired. Rows that still use it are errors, and are left out.

### Asset classes (`Classe`)

`Categoria` is the instrument (stock, FII, ETF, CDB...) and decides how it is priced.
`Classe` is why you hold it, and decides the allocation: an ETF can be gold, the dollar,
US stocks or crypto (issue #47).

- Fill `Classe` once per ticker. A blank cell takes the ticker's other explicit value, and
  the class is **one per ticker**, so the allocation sums to 100%.
- Fixed income derives it when blank: `RF-RDB` (Caixinha) and `RF-Fundo-DI` (Nu Reserva Imediata) are Pós-fixado,
  NTN-B is Inflação, LTN is Prefixado, and a CDB follows its ticker text (`IPCA` is
  Inflação, `CDI` is Pós-fixado, a bare rate is Prefixado). An explicit value wins.
- The names must be in `config/asset_classes.json`, with two facets per class: its
  currency and whether it is meant to hedge inflation. That is the intent, not a
  guarantee: FIIs are marked as hedges because rents are inflation-linked in theory. Reports can then show, for example, the share
  exposed to USD. The file has only generic names. Which ticker has which class stays in
  the private sheet.
- Warnings, never errors, because the row is still a valid transaction: a ticker with no
  class (once per ticker), a class not in the file, and a ticker with two classes.

`market/cotahist.py` reads B3's official COTAHIST files (issue #9): one ZIP per year,
about 100 MB, with the closing price of every ticker and day. `check-prices` loads
them and checks them against the ledger.

- Only the standard lot market (`010`) is kept. The parser checks the header and the
  trailer's record count, so a truncated download fails instead of losing days.
- Each year is cached with **all** its tickers in `~/.cache/luiza-reports/` (about
  1.5 MB per year), so a new ticker in the ledger needs no download. The first run
  downloads every year since the first trade (a few minutes). Later runs take seconds:
  finished years are never fetched again, and the current year is fetched at most once
  a day. If B3 is down, the cache is used with a warning.
- Tickers that were renamed (`renames` in `config/corporate_events.json`) have their
  old history joined to the new ticker, because the ledger uses the current one for
  older trades.
- **Prices are not adjusted for splits or bonus shares**, while some ledger quantities
  are. The units held on a date come from the corporate events (next section).
- The terminal shows counts by category. Tickers go to `output/prices-check.md`. The
  report lists held tickers with no price or with no price in the last 10 days (which
  includes the tickers of issue #2), and trades on a day with no close.
  Exit status: 0 nothing to report, 1 findings, 2 the check failed.

### Fixed income estimates

There is no statement for CDBs or Nu Reserva, so `valuation/fixed_income.py` estimates their
values from the terms, **before tax**, and reports must label them that way (issue #12). Nothing
needs typing: the terms are read from the ticker text. The Caixinha has statements, which
replace the estimate on the days they cover (see "Caixinha statements").

- Formats: `125% CDI`, `CDI + 2,05% a.a.`, `IPCA + 8,5%` (also `IPCA+8,5%`), and a fixed
  `14,3%`, `15,88% a.a.` or `12,25% prefixado`. `Venc. dd/mm/aaaa` gives the maturity, and
  a ticker without it has daily liquidity. Anything else is listed as `unknown-terms`
  with its row, and not valued. It is never guessed.
- Business days are the days the CDI was published, so no holiday calendar is needed.
  Accrual starts the business day after the date of the money. A fixed rate and the
  spread over the CDI or the IPCA count 252 business days a year.
- **CDB** (`RF-CDB`): each purchase grows from the amount paid until maturity, and sales take
  the oldest units first. After maturity the value stays at the maturity value, with a
  `past-maturity` warning until the ledger has the redemption.
- **Caixinha** (`RF-RDB`): the gross balance in its statement, on the days one covers. After the last
  statement, that balance and the ledger's later movements grow at the CDI percent in its name. With
  no statement, every deposit and withdrawal does.
- **Nu Reserva** (`RF-Fundo-DI`): the quotas held times the last quota price in the ledger,
  grown by the CDI since then. The quotas are right only if every come-cotas is in the ledger
  (see "Fund come-cotas and statements").
- The IPCA of a month comes out after it ends. A month without it uses the last published
  one, and the position is counted as estimated with an IPCA still to be published.

`check-fixed-income` values the positions as of the last CDI date and checks the method
against the ledger itself: every CDB sale has the price the bank paid per unit, and every
Nu Reserva trade has the quota price. The Caixinha estimate is checked against its statements, at
each month-end. The terminal shows counts and percentages, and the
values go to `output/fixed-income-check.md`. On the owner's ledger, the estimate of a CDB sale
had a median error of 0.01%, with 90% of them under 0.53% and the worst at 2.9% (all fixed-rate
and CDI CDBs: no IPCA CDB has been sold yet, so that method is not backtested). The Nu Reserva
quota price had a median error of 0.05%. Exit status: 0 nothing to report, 1 warnings, 2 failed.

### Corporate events and quantities

Renames, splits, bonus shares and exchanges are public market data, kept in this repo in
`config/corporate_events.json` with a source link per entry (issue #36 may move them to a tab
of the sheet). Tickers are as in the ledger, after renames:

```json
{
  "renames": {"OLDX3": "NEWX3"},
  "splits": [
    {"ticker": "NEWX3", "ex_date": "2029-04-16", "old": 1, "new": 2, "ledger_adjusted": true, "source": "link"}
  ],
  "bonuses": [
    {"ticker": "NEWX3", "ex_date": "2029-05-02", "percent": "12.5", "source": "link"}
  ],
  "exchanges": [
    {"ticker": "MERG3", "new_ticker": "BUYR3", "ex_date": "2029-06-03", "ratio": "1.544", "source": "link"}
  ]
}
```

- `renames`: tickers that changed, as printed in the notes and as in the ledger.
- `splits`: splits (`old` 1, `new` 2 means each unit became 2) and reverse splits (`old` 10,
  `new` 1). `ex_date` is the first trading day with the new quantities.
- `ledger_adjusted` says whether you rewrote the ledger quantities of earlier trades in the
  units after the split (`true`), or left them as they were on the day (`false`). It is
  required, because the answer changes the quantities. The trading notes show which: a
  ledger quantity that is a multiple of the note's is adjusted.
- `bonuses`: bonus shares, with `percent` as text. The ledger never has them.
- `exchanges`: mergers and share conversions (issue #2), where each unit of `ticker` became
  `ratio` units (text) of `new_ticker`, a different asset with its own quotes. Unlike a rename,
  the ledger keeps the old ticker for the trades before `ex_date`, the first day the units are
  held as the new ticker. A conversion in steps (PN to PNC to ON) is one entry per step. The
  ledger never has the exchange, nor the cash of the fraction or of redeemed shares.

`ledger/quantities.py` rebuilds the units held on any date from the ledger and these events,
in the units B3 quoted that day, which is what the unadjusted COTAHIST prices need. It undoes
the splits written into the ledger, then replays the events in order. A bonus or a reverse
split keeps whole units only, because the broker pays the fraction in cash. So does an
exchange, which moves the units to the new ticker: an entitlement below one unit closes the
position. A ticker received in an exchange has the category and class of the one it came from,
unless the ledger has its own rows. The whole bonus
shares stay in the position. The cash of the fraction is treated like a dividend: it isn't
tracked, and when you reinvest it, it shows up as a purchase in the ledger. An event applies from its ex date, before that day's trades.

`check-events` asks B3 for the splits and bonus shares of the held stocks, BDRs and FIIs, and
reports the ones this file lacks. B3's list doesn't go back as far as the ledger, so it finds
new events, not the history. The terminal shows counts, and the tickers go to
`output/events-check.md`. Exit status: 0 nothing missing, 1 events missing, 2 incomplete.
ETFs and infrastructure funds are not checked, because B3 has no events page for them.

### Benchmark data

`refresh-market-data` fetches the series the portfolio is compared with (issue #10),
and keeps them in `~/.cache/luiza-reports/` (`$XDG_CACHE_HOME/luiza-reports/` when
set), outside the repo. It needs no credentials and no private data, and the cache can
be deleted at any time.

- **CDI**: daily rate (SGS series 12) from Banco Central, in percent, as published.
- **Ibovespa**: daily closes in points from Yahoo Finance (unofficial). The
  history is requested with explicit dates, and refused if it is not daily.
- The current day is not used: the CDI is usually not published yet, and the
  Ibovespa bar is still changing. The last data date is printed, and reports
  must show it.
- Each run fetches only the days after the last run, plus 7 days of overlap. If
  a source is down, the cache is used with a warning when it covers the period,
  and the command fails otherwise. `--start YYYY-MM-DD` sets the first day
  (default 2021-01-01).

- **IPCA**: monthly variation (SGS series 433) in percent, dated the first day of the
  month. The latest month comes out days after it ends, so each refresh looks back 100
  days, and the last data date shows how far it goes.
- **Tesouro Direto**: the morning base price (`PU Base Manha`) of each bond, from the
  Tesouro Transparente CSV (about 15 MB). It is downloaded at most once a day, and only
  the bond types the ledger can hold and the days since the start are cached. A ledger
  bond is found by its type and maturity year, as in `Tesouro IPCA+ 2035`. A name that
  matches no bond, or two bonds of the same year, gets no price and is never guessed.

### Checking the ledger against the notes

`check-notes` compares both directions: trades in the notes that are missing
in the ledger, and ledger rows with no note. It only alerts, and never changes
the sheet or the notes.

- The terminal shows dates, row numbers, column names and counts, so it is safe
  to paste in issues.
- Names and values go to `output/notes-check.md`, readable only by you.
  `output/` is ignored by git and holds everything the tool generates.
  `--report <file>` changes the location, but inside this repo only `output/`
  and `temp/` are accepted, and never the local notes folder.
- The exit status is 0 when there is nothing to report, 1 when there are
  findings and 2 when the check is incomplete, for example because a PDF could
  not be parsed.
- From Drive, an incomplete folder listing or download stops the check with
  exit status 2, so that missing files never look like missing notes. Every
  download is checked against Drive's checksum. Nothing is cached on disk.
- Two files with the same name in one Drive folder are both read. The report
  shows them with their Drive ID in brackets after the name.
- Screenshots and other files that aren't PDFs are listed as not read.

### Caixinha statements

Caixinha has no notes. Its rows are compared with the statement that Nubank's support sends on
request, as a PDF in Portuguese (`Extrato de Rendimentos - Caixinha RDB`). It is a manual step, done
about every 6 months. Put the PDF anywhere in the notes folder, preferably named:

```text
nubank-caixinha-extrato-YYYY.pdf
```

`YYYY` is the year of its period, so there is one file per year, and a newer statement of a year
replaces the older file. The content decides what a file is, and the name is only a convention:

- `check-notes` reads the whole folder, so it uses a statement with any name. A different name gives a
  warning and exit status 1, and the detailed report lists the file.
- `report` and `check-fixed-income` don't download every note, only PDFs with `caixinha` in the name, or
  with `extrato` and no `fundo`, in any case. That leaves out the monthly fund statements. They warn about
  a different name too. **A statement with any other name is not found by them**, so it would be estimated
  from the last statement they found, which their terminal line shows.

What the statement has:

- One row per calendar day, with balances and no list of movements. Movements are the changes in
  `Valor Investido`, so each day is netted.
- `Rendimento` is the interest still in the balance, and it falls on a withdrawal. `IR` and `IOF` are
  what would be due on a redemption that day, not what was paid.
- A row has the deposits of its day, and the interest up to the business day before.

What `check-notes` compares, alerting only:

- A day with only deposits must change the invested value by exactly what the ledger has.
- A withdrawal in the ledger is the cash received, with interest and after tax. It must be no less
  than the principal that left, and no more than that plus the interest available. The day's interest
  isn't known to the cent, so it is bounded by 0.1% of the balance, and a small error can pass.
- A movement in the statement that the ledger lacks, and a ledger row on a day with no movement.
- The statement has to add up, have continuous days and fit its period. Statements can overlap if they
  agree, can't leave a gap, and must be of one Caixinha. Anything else is a problem with the file, never
  a ledger error, and the exit status is 2.
- Rows outside the statements' period count as not covered, with no alert.

The ledger is assumed to have one Caixinha. Personal data in the statement's header is never read into
the tool's results or reports.

Units bought in a public offer (subscrição, or sobras de subscrição) have no
trading note either. Write the word `subscrição` in `Descrição` (any case, with
or without accents). Such a row with no note isn't reported as missing a note.
It is listed as a subscription, and it alerts only if it doesn't look like a
primary offer: a purchase of a whole, positive number of units, with no B3
fees, and a total equal to quantity × price + fees + IRRF. If a note is found
for it, it is checked against the note as usual.

When an issuer fails and the deposit insurance (FGC) pays the money back, the note can have another date
than the day the money arrived. Keep the real day in `Data`, and write the word `FGC` in `Descrição` (any
case). Whatever the asset, `check-notes` then accepts any difference between the two dates, and only lists
it in the detailed report, as a convention. The other columns are checked as usual. A date typo in such a
row isn't found, so check the date by hand. FGC only covers fixed income, so `check-ledger` warns about an
`RV-*` row with the word.

### Fund come-cotas and statements

Twice a year, in May and November, a fund takes quotas to pay income tax (come-cotas). No cash
is received, so record it as a `Venda` of the fund (`RF-Fundo-DI`) with:

- `Qtde`: the quotas taken, negative like any sale.
- `Preço por cota`: the tax divided by the quotas, which is the quota price that day.
- `Preço total`: `0`. `IRRF`: the tax.
- `Descrição`: `come-cotas` (any case, with a hyphen or a space).

`check-notes` compares such a row with the come-cotas line of the fund statement: day, quotas
and tax. Without the word, the row is taken as an ordinary sale, and neither side is matched.

Fund statements also print the balance at the end of the month. `check-notes` compares it with
the ledger's quotas on that day times the quota price, which it estimates from the fund's own
movements around that day. A missing or wrong row shifts the difference from its month on, so
only the month where it changes is reported. A difference found at the first statement comes from
before it. The estimate is only good to about 0.2%, so this finds missing movements, like a
come-cotas, and not small typos, which the row checks find. A month with no movements on either
side can't be priced, and isn't compared, unless its balance is zero.

Renames and splits are in `config/corporate_events.json` (see "Corporate events and quantities"). When a ledger
quantity is a whole multiple of the note's, as when the ledger was adjusted for later splits (`ledger_adjusted`), the
check accepts it only if the splits after the trade explain the exact ratio. Otherwise it alerts, because a typo looks
the same.

Optional private settings go in `~/.config/luiza-reports/notes.json`, outside
the repo, because file names can carry private details:

```json
{
  "exclude": ["folder/file.pdf", "other-folder/*"],
  "acknowledged": ["id from the detailed report"]
}
```

- `exclude`: files that don't belong to this portfolio. Each entry is the whole path, starting inside the
  folder of `LUIZA_NOTES_DRIVE_URL` (or `LUIZA_NOTES_DIR`), as the detailed report shows it. If that is a
  parent of the notes folder, the path includes the notes folder's name. `*` also matches `/`, so
  `*2029/Extra_Data/file.pdf` works in both cases. `check-notes` warns about entries that match no file.
- `acknowledged`: findings that shouldn't alert again. An ID survives moved rows,
  but the finding alerts again if its values change.

Limits of the check:

- A note without tickers prints only company names, so the ticker of those rows
  is not checked. The detailed report lists them.
- A `Descrição` like `ex-OLDX3` is accepted as a rename.
- Tesouro notes don't print the rate, so it is not checked.
- Unit prices of CDB and fund rows are compared through quantity × price, to the
  cent, because those notes round the unit price.
- The category is only used to choose the kind of note.

## Contributing

- This repo is public. Never commit ledger data, balances, generated reports or
  credentials, and keep them out of issues and PRs too. Tests use synthetic data.
- Add dependencies with `uv add <package>`, and commit both `pyproject.toml` and
  `uv.lock`.
- Work on a branch and open a pull request. The
  [GitHub CLI](https://cli.github.com/) (`gh`) is the easiest way to push and
  open PRs.

## The report command

`uv run report` values the portfolio from real data only and writes `output/pie-allocation.png`,
`output/returns-vs-benchmarks.png` and the private `output/report-details.md` (slices, what was left
out and why, the return, and the Caixinha's interest per month). The interest stays out of the images.
The terminal shows counts only.

- **Value**: units held that day (corporate events applied) times the B3 close; Tesouro bond prices;
  the Caixinha from its statements; CDB, Nu Reserva and the Caixinha after its last statement from the
  estimates of `check-fixed-income`, before tax. Without a usable statement, the Caixinha is estimated
  too, and the terminal says why. What cannot be
  valued (no recent price, oversold, unknown terms) is left out and listed, never guessed. The
  command exits 1 when anything was left out, and the charts say how many positions it was.
- **Return**: time-weighted, chained month by month. The contribution of a month is assumed to be
  its first transaction day, because the ledger has no contributions column. The details file shows
  how much the result changes if every contribution were on the first day of the month.
- **Benchmarks**: CDI, Ibovespa (a total return index, so it includes dividends) and IPCA, from the first contribution. The IPCA only
  includes months already published and is never estimated. It is left off the chart when no month of
  the period is published.
- **Period**: `--start YYYY-MM` and `--end YYYY-MM` are optional, and both months are included. Only whole
  months can be chosen, so the contribution of a month is always inside the period. Every line restarts
  at 0% from the last day of the month before, and the pie is as of the end of the period. The current
  month is allowed, up to the last day with data. A month before the first contribution or after the
  data is cut to what exists, with a note in the terminal. A period with no data is an error.
- **Daily or monthly points**: the return chart has a point per trading day when the period has up to 12
  calendar months, and one per month when it is longer. `--daily` and `--monthly` choose it instead, with
  or without a period. The month-ends are the same in both. The IPCA stays monthly, because no daily
  IPCA is published.
- **Money in transit**: the ledger has no cash balance, so on a daily line money between a sale and the
  next purchase looks like a fall, and reinvested income or a contribution split over two days also moves
  it. Nothing is smoothed: the details file of a daily run lists the days when this was over 0.5% of the
  portfolio, and the terminal shows how many.
- **File names**: a filtered or daily run never replaces the files of a plain one. The period is added to
  the three names, as in `returns-vs-benchmarks-2029-01-to-2029-06.png`, and `-daily` to the chart and the
  details file.
- **Pie**: grouped by `Classe` when every valued position has one, otherwise by instrument. Every group
  has its own slice, however small, up to ten (one color each). Past that, the smallest share `Outros`,
  and the details file lists them. Large and small slices alternate around the ring, which turns to
  the start angle where no leader line crosses the ring or another line. With ten slices the labels
  get smaller.

## The monthly routine

`uv run monthly-post` is the one command to run each month. It reads the sheet, the notes folder and
the B3 prices once each, and gives the same data to each step, in this order:

1. `check-ledger`, 2. `check-notes`, 3. `check-events`, 4. `check-prices`, 5. `check-fixed-income`,
6. `report` (the pie and the return chart), 7. `post-contribution`.

- Each step prints its usual summary and writes its usual private report to `output/`. A last table lists
  every step with its result and its report.
- A failure in steps 1 to 3 (exit status 2: ledger errors, notes that can't be read, B3 events that
  couldn't be checked) stops the routine before any image is drawn. The other checks still run, so one
  run shows every problem. Ledger errors stop everything, because every step would fail on them.
- Warnings and findings don't stop it: the images are drawn and the exit status is 1. `--strict` stops
  before the images on any warning or finding instead.
- Steps 4 and 5 never stop it: what they find shows in the report, as positions left out.
- `--month YYYY-MM` picks the contribution post's month. The pie and the return chart are always as of
  the last day with data, with the whole history, month by month: only `report` has `--start`, `--end`,
  `--daily` and `--monthly`. `--skip-prices` skips `check-prices`, and `report` then loads the B3 prices
  itself.
- Exit status: 0 done and nothing to report, 1 done with warnings or findings, 2 a step failed or the
  images were not drawn.

The individual commands are still there, to look into one problem at a time.

## The contribution post

`uv run post-contribution` writes two images to `output/`: the month's contribution, and what moved in
the previous month after its contribution. `--month YYYY-MM` picks another month. No text is generated:
everything comes from the ledger by fixed rules.

- **Contribution**: the purchases on the month's first transaction day. If their new money is under
  R$ 199, the next transaction day is included, when it is at most 4 days later. Rows are never split,
  so the total shown is the real one, such as R$ 200,37.
- **New money** is purchases minus sales, so redemptions reinvested on those days don't count. They are
  listed as deductions.
- **Movements**: everything else in the month, summed per ticker, redemptions apart from purchases.
- **Post number**: the count of months with transactions.
- **Icons**: the asset's `Classe` chooses the icon when that class has one (`CLASS_ICONS` in
  `report/post.py`: Inflação, Cripto, Ouro, Dólar, Renda fixa internacional, Imóveis, Ações Brasil,
  Ações EUA). Otherwise the category does. The icons are the SVG files in `report/icons/` (see "Editing the icons").
- A contribution more than R$ 10 away from R$ 200 is still drawn, with a warning and exit status 1.
  `output/post-details.md` lists its rows.

### Editing the icons

Each drawing is its own file in `src/luiza_reports/report/icons/`, including the piggy bank, the cart and the
`luiza_assets` line. Open one in any SVG editor, such as Inkscape or Figma, or in a text editor.

- Keep the file name and the `viewBox`, which sets the drawing area.
- Draw text as paths: an icon can't use the page's font.
- Run `uv run preview-icons` and check `output/icon-options.png`, at large and post sizes.
- A new icon is a new file, plus its name in `KINDS` or `CLASS_ICONS` (`report/post.py`).
