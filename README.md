# luiza_assets_reports
Generates performance reports on a specific investment portfolio.

## Setup

Needs Python 3 only, with no packages to install.

The ledger's Google Sheets URL is private and must never be stored in this
repo, not even in an ignored file. Keep it in a file in your home folder:

```bash
mkdir -p ~/.config/luiza-reports
nano ~/.config/luiza-reports/env
chmod 600 ~/.config/luiza-reports/env
```

Open the ledger tab in the browser, copy the full URL, including `gid`, and put
it in that file, keeping the quotes:

```bash
export LUIZA_SHEET_URL="<URL of the ledger tab>"
```

Load it in every new terminal by adding this line to `~/.bashrc`:

```bash
. ~/.config/luiza-reports/env
```

For now the sheet must be shared by link. Private access is tracked in
[issue #8](https://github.com/mateusmachado90/luiza_assets_reports/issues/8).

## Usage

```bash
python3 scripts/ledger_summary.py                     # read the Google Sheet
python3 scripts/ledger_summary.py temp/<export>.csv   # read a CSV, to compare
python3 -m unittest discover tests                    # offline tests
```
