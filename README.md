# luiza_assets_reports
Generates performance reports on a specific investment portfolio.

## Setup

### 1. Install uv

The project uses [uv](https://docs.astral.sh/uv/) to manage Python and its
dependencies. `pyproject.toml` lists the dependencies, and `uv.lock` pins their
exact versions. Install uv once per machine:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

You don't need to install anything else. The first `uv run` creates a `.venv`
folder in the project with the locked versions. Later runs keep it in sync with
`uv.lock` automatically.

### 2. Get a service account key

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

### 3. Configure the tool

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

## Usage

```bash
uv run scripts/ledger_summary.py                               # read the sheet
uv run python -m unittest discover tests                       # offline tests
LUIZA_LIVE_TEST=1 uv run python -m unittest tests.test_live_sheet  # check the real sheet
```

The live check compares every cell the tool reads with the text the sheet
displays. It prints only row numbers, column names and counts.
