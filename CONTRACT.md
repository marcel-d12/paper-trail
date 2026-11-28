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
- **`events` is the replay log**: the UI shows the state after step n. A person-case link exists from the first
  event naming its person and case; it starts at the prior, proof level 0, status `candidate`.
  `probability_changed` (one per named likelihood ratio) and `proof_level_changed` carry `from` and `to`;
  `person_cleared` / `person_accused` set the status; `ready_to_accuse` is derived from the two thresholds. Any
  other item (signal, evidence, request) is visible from the first event whose `refs` contain its ID.
- **`relations` are the edges of the person network**: user to user, vendor or customer, with kind and count.

## Changes

- v0 (Sat 28 Nov): first version, written before any real data was seen. Nothing in it is dataset-specific.
- v0, Sat 28 Nov 12:30: `accusation_sent` / `accusation_answer` in the request ledger now use the API's own field
  names (`employee_id`, `transaction_ids`, `document_ids`, `reasoning`).
- v0, Sat 28 Nov 14:50: `next_requests[]` gains three optional numbers, `probability`, `flagged_amount` and
  `damage_weight`. `expected_gain` is now the ranking score `probability x damage_weight` (Marcel: weight the
  queue by financial damage too). Files without the new fields stay valid.
- v0, Sat 28 Nov 15:30: `person_case_links[]` gains the optional `proof_steps` (level, statement, evidence IDs, signal
  IDs: why the level is what it is) and `proof_note`; `next_requests[]` gains the optional `follow_up` (the case has
  documents but is not proven yet; such entries come first). Evidence of kind `requested_document` now appears as soon
  as an answered request is read; a person the documents point at gets a link even without a ledger signal, and its
  first event is a `document_read`. Files without the new fields stay valid.
- v0, Sat 28 Nov 15:30 (Layer B): `next_requests[]` gains the optional fields `expected_persons`, `optimism_bonus`,
  `below_stop_line`, `family`, `family_evidence` and `answers_held`; `expected_gain` is now
  `(expected_persons + optimism_bonus) x damage_weight`. A likelihood ratio named
  `family_evidence_<n>_confirmed_<m>_cleared` on a link is what an answer to another case of the same family did to
  this one; its `probability_changed` event cites the request that caused it. Events are now in request order:
  each `request_made` is followed by what its answer showed. A case cleared by a requested document gets
  `queue: cleared`, and its open links a `person_cleared` event with the quoted reason. Older files stay valid.
- v0, Sat 28 Nov 17:30: `person_case_links[]` gains the optional `accusation` (when it was sent, how much it cited and,
  on the practice case only, the API's own answer under `practice_api`); such a link has status `accused` and a
  `person_accused` event. `next_requests[]` gains the optional `follow_up_kind` (`personnel_file`: an entry of the
  person who set up a payee, asked for because the personnel file that comes with it decides the tie). A person the
  case is about (an expense claimant, an employee on the payroll) now always gets a link once documents are read.
  Older files stay valid.
