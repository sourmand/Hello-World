# rules/

Rules are data, not code (CLAUDE.md rule 5). Tax slabs, deduction limits,
card fee rules and due dates live here as versioned files, never as
constants in Python.

Every rules file must carry:

- `effective_from`: the first date the rule applies (ISO `YYYY-MM-DD`)
- `source_url`: an official source (Income Tax Department, RBI, EPFO, the
  issuer's own fee schedule, ...)
- a version or date in the file name, e.g. `tax_slabs_new_regime_2026-04-01.toml`

When a rule changes, add a new file with a later `effective_from` and keep
the old one, so past years still compute correctly.

Milestone 1 (ledger and net worth) needs no rules, so this folder is empty
for now.
