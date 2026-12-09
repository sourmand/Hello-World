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
2. **Accounts**: add each account (type, holder, liquid or locked, unlock
   date) and its values. Type amounts in rupees, e.g. `12,34,567.89`. For
   credit cards and loans enter the outstanding amount; for insurance, the
   cover amount.
3. **Net worth**: pick an as-of date to see the totals.

Every figure shows the oldest as-of date among the values behind it. A manual
value more than 90 days old is marked ⚠ stale.

## Run the tests and linter

```bash
uv run pytest
uv run ruff check
uv run ruff format --check
```

Tests use only invented data from `tests/fixtures/`.

## How it works

- `app/models/`: SQLAlchemy tables (household, member, account, holding,
  snapshot, cash_flow) and enums. Money is integer paise in `BigInteger`
  columns; enums are strings with CHECK constraints.
- `app/services/money.py`: parse rupee text to paise; format as `₹12,34,567`,
  `₹12.3 lakh`, `₹1.2 crore`. No floats anywhere (a test checks the code).
- `app/services/ledger.py`: add, edit and delete households, members,
  accounts and holdings. Each value save also writes that month's snapshot.
- `app/services/networth.py`: `net_worth(session, household_id, as_of)`.
- `app/ui/`: the Streamlit pages.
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
