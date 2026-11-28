# Data contract

`contract/schema.json` (JSON Schema 2020-12) is what the engine writes and the UI reads: one JSON file per run.
`contract/fixture.json` is a small, fully synthetic example (every name, ID and amount in it is invented).
`tests/test_contract.py` validates the fixture, checks that every reference resolves, and checks that the lines
written by `sampling/client.py` match the `request_ledger_entry` shape.

Rules the shape enforces:

- **User ID and person are separate** (`users` vs `persons`); the mapping carries its own citation.
- **One citation shape** (`source`) for free files, requested documents and ledger rows:
  `source_type`, `id`, `locator {unit, value}`, verbatim `quote`.
- **Suspicion and proof level live only on `person_case_links`**; suspicion is prior odds times named
  likelihood ratios, so the UI can show the calculation.
- **Amounts are formulas** over cited ledger lines (`amount.terms`), with net, VAT and gross separate.
- **Cleared and error cases stay** in `cases` with `queue` = `cleared` / `error_no_benefit`.
- **The request ledger is data**, in exactly the client's event shapes.
- **`events` is the replay log**: the UI shows the state after step n.

## Changes

- v0 (Sat 28 Nov): first version, written before any real data was seen. Nothing in it is dataset-specific.
