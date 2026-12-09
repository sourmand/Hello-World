FIRE Tracker — project instructions for Claude Code
What we are building
A personal finance app for Indian professionals pursuing financial independence (FIRE). Its single headline metric is the FI date: the date the user's investable corpus can cover their spending for good. Every feature either keeps that date accurate or shows how a decision moves it (in months gained or lost).
Phase 0 is a local-first app for one household (the founder's own). It must be useful with statement uploads and manual entry alone. Automated Account Aggregator (AA) feeds come later and must plug into the same ledger without a rebuild.
Stack (keep it simple)

* Python 3.12, FastAPI for the API, SQLite via SQLAlchemy (Postgres-compatible schema)
* Frontend: Streamlit for Phase 0 (speed over polish); a proper web front end comes later
* PDF parsing: pdfplumber (and an open-source CAS parser if its licence allows; check first)
* Tests: pytest. Every calculation and every parser has tests.
* Package management: uv. Lint/format: ruff.

Non-negotiable rules

1. Privacy. Real financial data never leaves this machine. No external API calls with user data. Real statements live in `data/private/` which is git-ignored. Never commit, print or log account numbers, PAN, UAN or full statement contents.
2. Synthetic data for tests. Fixtures in `tests/fixtures/` are invented. Never copy a real statement into the repo.
3. Money is exact. Store amounts as integer paise (or `Decimal`), never floats. Display in Indian format: ₹12,34,567 and lakh/crore shorthand (₹12.3 lakh, ₹1.2 crore).
4. Indian conventions. Financial year runs 1 April–31 March. From 1 April 2026 the Income-tax Act, 2025 applies ("tax year"); earlier years follow the 1961 Act.
5. Rules are data, not code. Tax slabs, deduction limits, card fee rules and due dates live in versioned files under `rules/` with an effective-from date and a source URL. Never hard-code a tax rate in logic.
6. No investment advice. The app shows trade-offs in the user's own numbers. It never recommends a specific fund, stock or product.
7. Every value has provenance. Each balance/holding records its source (`aa`, `upload`, `manual`), the source file or entry, and an as-of date.

Data model (core)
household → member → account (institution, type, holder, source) → holding (instrument, units, value_paise, as_of) → monthly snapshot. Cash flows (income, expenses) sit beside it to compute the savings rate. Each account/holding is tagged `liquid` or `locked` with an unlock date (EPF, PPF, NPS). Asset types: savings, FD, RD, mutual fund, stock/ETF/REIT, bond/G-sec, EPF/VPF, PPF, NPS, insurance (cover amount, not a balance), property, gold, ESOP, credit card, loan.
FIRE engine (reference formulas)

* FI number: F = E × m, where E = annual expenses, m = multiple (default 30, range 25–33)
* Years to FI, in today's rupees with real return r, current corpus P, annual savings S: n = ln((F·r + S) / (P·r + S)) / ln(1 + r)
* Default personal inflation 6%; replace with measured spending growth after 12 months.

Golden test cases (must always pass):

* E = ₹18 lakh, m = 30 → F = ₹5.40 crore
* P = ₹1.5 crore, S = ₹30 lakh, r = 5% → n ≈ 8.6 years
* Same, but E − ₹1.2 lakh and S + ₹1.2 lakh → n ≈ 7.7 years
* r = 4% → 9.2; r = 6% → 8.1; S = ₹20 lakh → 10.2; S = ₹40 lakh → 6.7

Milestones (one per session; plan first, then build, then test)

1. Ledger + manual entry + net-worth screen (liquid vs locked)
2. CAS import (depository and CAMS/KFintech): parse, de-duplicate, reconcile
3. Imports: EPFO passbook, bank statement, credit-card statement
4. FIRE engine: FI number, FI date, progress %, monthly snapshots, golden tests
5. Decision simulators: prepay-or-invest (with a return range), big-purchase check
6. Monthly FI report, money calendar alerts, safety-net check, money-found tracker
7. Tax planner v1: old vs new regime on actual numbers, deduction room, deadlines Later: payment optimiser, spending insights, guilt-free spending number, AA feeds.

How to work in this repo

* Start each milestone by proposing a plan and the files you will touch; wait for approval.
* Write tests before or with the code. Run `uv run pytest` and `uv run ruff check` before saying a milestone is done.
* Small commits with clear messages, one milestone per branch.
* When a tax or fee rule is needed, cite an official source in the rules file; if unsure, stop and ask rather than guess.
