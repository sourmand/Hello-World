# FIRE Tracker

A local-first personal finance app for an Indian household working towards
financial independence. Milestone 1 is the ledger: enter your household, its
accounts and their values by hand, and see net worth split into liquid and
locked money, by asset type and by member.

Project rules and the roadmap are in [CLAUDE.md](CLAUDE.md). The most important
one: real financial data never leaves your machine. It lives in
`data/private/`, which git ignores.

## Setup

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and all
dependencies for you:

```bash
uv sync
```

## Run the app

```bash
uv run fire-tracker
```

This opens the app at http://localhost:8501. Your data is stored in
`data/private/fi.db`. To use a different database, put
`FI_DATABASE_URL=sqlite:////absolute/path/to/file.db` in a `.env` file in the
project root (the schema is Postgres-compatible too).

First use:

1. **Household**: name the household and add its members.
1. **Import CAS** (optional): upload a CAS PDF from CAMS, KFintech, NSDL or CDSL
   and type its password. You see a preview first: counts, the statement's
   printed total vs the parsed total (they must match to the paisa or the
   import is refused), which member each PAN belongs to, and how the
   statement compares with your manual entries. Nothing is saved until you
   confirm.
2. **Accounts**: add each account (type, holder, liquid or locked, unlock
   date) and its values. Type amounts in rupees, e.g. `12,34,567.89`. For
   credit cards and loans enter the outstanding amount; for insurance, the
   cover amount.
3. **Net worth**: pick an as-of date to see the totals.

Every figure shows the oldest as-of date among the values behind it. A manual
value more than 90 days old is marked ⚠ stale.

## Importing CAS statements

- **Supported:** CAMS / KFintech detailed mutual fund CAS (holdings and
  transactions) and NSDL / CDSL depository CAS (holdings only; the parser
  does not read their transaction ledger).
- **Privacy:** the password is used in memory once and never stored or logged.
  The PDF is not kept, only its SHA-256 fingerprint. PANs are stored as their
  last 4 characters. Folio and demat numbers are stored only as an HMAC
  (keyed by `data/private/import_key`, created on first import; back it up
  with your database, or re-imports will not recognise earlier accounts) plus
  their last 4 digits.
- **Re-imports are safe:** the same file is ignored; a newer statement updates
  values and adds only new transactions; an older one only fills in history.
- **Purchase lots** are built first-in first-out from transactions, with
  stamp duty added to cost. Request your CAMS/KFin CAS "since inception" to
  get every lot's cost; otherwise the opening balance becomes one lot with
  unknown cost. Demat statements carry no purchase cost.
- **Parser:** [casparser](https://pypi.org/project/casparser/) (MIT licence),
  behind our own interface in `app/importers/parsers.py`. The printed total is
  read separately with pdfplumber.

### Checking a real statement locally

```bash
uv run python scripts/parse_report.py data/private/your-cas.pdf
```

It asks for the password and prints only counts, totals and PASS/FAIL, never
names, PAN, folio numbers or file names. Keep the PDFs in `data/private/`
(the script refuses files anywhere else) and do not commit the output.

## Database migrations

The schema is managed by Alembic; the app upgrades the database on start.
After changing a model:

```bash
uv run alembic revision --autogenerate -m "what changed"
uv run alembic upgrade head
```

`tests/test_migrations.py` fails if the models and migrations disagree, or if a
migration cannot be downgraded.

## Run the tests and linter

```bash
uv run pytest
uv run ruff check
uv run ruff format --check
```

Tests use only invented data from `tests/fixtures/`. The CAS tests build
synthetic, password-protected PDFs on the fly (`tests/fixtures/cas_builder.py`).

## How it works

- `app/models/`: SQLAlchemy tables (household, member, account, holding,
  snapshot, cash_flow) and enums. Money is integer paise in `BigInteger`
  columns; enums are strings with CHECK constraints.
- `app/services/money.py`: parse rupee text to paise; format as `₹12,34,567`,
  `₹12.3 lakh`, `₹1.2 crore`. No floats anywhere (a test checks the code).
- `app/services/ledger.py`: add, edit and delete households, members,
  accounts and holdings. Each value save also writes that month's snapshot.
- `app/services/networth.py`: `net_worth(session, household_id, as_of)`.
- `app/importers/`: CAS import (parser adapter, printed totals, validation,
  importer, lots, reconciliation).
- `app/ui/`: the Streamlit app; pages are in `app/ui/views/`.
- `migrations/`: Alembic migrations.
- `scripts/parse_report.py`: local-only check of a real CAS.
- `rules/`: versioned rule files (tax slabs, fees) in later milestones.

Accounting choices:

- A holding stores its amount in one of `value_paise` (assets),
  `outstanding_paise` (credit cards, loans) or `cover_amount_paise`
  (insurance, never counted in net worth).
- Liquidity is set on the account; a holding may override it. EPF/VPF, PPF
  and NPS default to locked. A locked value whose unlock date has passed
  counts as liquid.
- Liabilities count against the bucket their account is in (liquid by
  default) and against their holder in the by-member view.
- Net worth on a date uses each holding's latest monthly snapshot dated on or
  before that date.
