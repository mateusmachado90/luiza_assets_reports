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

## Git

- Work on a branch and open a PR. The owner merges.
- Git has no stored HTTPS credentials here, so push with:

  ```bash
  git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push -u origin <branch>
  ```

## Current state

`scripts/ledger_source.py` reads the ledger from the Google Sheet in the
`LUIZA_SHEET_URL` environment variable. `scripts/ledger_summary.py` is a
temporary proof of concept that prints totals from it. Standard library only.

```bash
python3 scripts/ledger_summary.py                     # Google Sheet
python3 scripts/ledger_summary.py temp/<export>.csv   # CSV, for comparison
python3 -m unittest discover tests
```

Never write the sheet URL or ID to any file in this folder, tracked or ignored,
or to issues, PRs or logs. The setup is in the README.

Issue #6 sets up the project and replaces this section with real commands.
