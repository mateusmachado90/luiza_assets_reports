# luiza_assets_reports
Generates performance reports on a specific investment portfolio.

## Requirements

- Linux or macOS, with `bash`, `curl` and `git`. On Windows, use WSL.
- A Google account that can use Google Cloud. The free tier is enough.
- Access to the ledger spreadsheet, to share it with the service account.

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

### 3. Get a service account key

The ledger stays private. The tool reads it as a Google service account with
read-only access:

1. In the Google Cloud console, create a project, enable the Google Sheets API
   and create a service account. It needs no roles.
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
home folder:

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

### 5. Point the tool at the trading notes (optional)

The note checker reads a local copy of the Google Drive folder that holds the
trading notes (live access is issue #25). Keep the copy in `temp/`, which is
ignored, or outside this repo, and add its path to the same env file:

```bash
export LUIZA_NOTES_DIR="<folder with the trading notes>"
```

The folder is only read. Subfolders and file names don't matter.

## Usage

```bash
uv run scripts/ledger_summary.py                               # read the sheet
uv run scripts/check_notes.py                                  # check the sheet against the notes
uv run scripts/check_notes.py --notes-only                     # only test that the notes can be read
uv run python -m unittest discover tests                       # offline tests
LUIZA_LIVE_TEST=1 uv run python -m unittest tests.test_live_sheet  # check the real sheet
```

The live check compares every cell the tool reads with the text the sheet
displays. It prints only row numbers, column names and counts.

### Checking the ledger against the notes

`check_notes.py` compares both directions: trades in the notes that are missing
in the ledger, and ledger rows with no note. It only alerts, and never changes
the sheet or the notes.

- The terminal shows dates, row numbers, column names and counts, so it is safe
  to paste in issues.
- Names and values go to `~/.local/state/luiza-reports/notes-check.md`
  (`--report <file>` changes that). It can't be written inside this repo or
  inside the notes folder.
- The exit status is 0 when there is nothing to report, 1 when there are
  findings and 2 when the check is incomplete, for example because a PDF could
  not be parsed.
- Screenshots and other files that aren't PDFs are listed as not read.

Caixinha has no notes, so its rows are counted as not covered.

Optional private settings go in `~/.config/luiza-reports/notes.json`:

```json
{
  "exclude": ["folder/file.pdf", "other-folder/*"],
  "renames": {"OLDX3": "NEWX3"},
  "acknowledged": ["id from the detailed report"]
}
```

- `exclude`: files that don't belong to this portfolio.
- `renames`: tickers that changed, as printed in the notes and as in the ledger.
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
