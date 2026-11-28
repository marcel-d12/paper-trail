# Paper Trail

An investigation tool for auditors: find the people behind the fraud, prove it with documents, and request as few
documents as possible. Built at BIG BERLIN HACK (28–29 November 2026, Berlin) for the Cortea track
"Audit Clue: Who Cooked the Books?". Solo project.

**Status: scaffold.** This README grows with the project.

## What is here so far

- `sampling/client.py`: the only module allowed to talk to the counted document-request API. Disk cache (no
  transaction ID is ever sent twice), append-only ledger (every ID is logged before it is sent), hard cap, and an
  explicit approval gate for every live request and every accusation. IDs that were logged but never left the
  machine can be voided, checked against the leaderboard count. A mock transport runs everything offline.
- `.claude/hooks/guard-sample-api.sh`: a Claude Code hook that blocks any shell command addressing the API host
  directly, so that an agent cannot burn counted requests by accident.
- `contract/schema.json`, `contract/fixture.json`, `CONTRACT.md`: data contract v0 between engine and UI, with a
  synthetic fixture (all names, IDs and amounts invented).
- `ledger/`: the request ledger (data, committed; documents themselves are not committed).

## UI

`ui/` is the auditor's front end: React, TypeScript and Vite, no backend. It reads one run file in data contract v0
and makes no other request: system fonts, no CDN, nothing sent anywhere. The default run is `ui/public/run.json`, a
copy of the synthetic fixture; another run is loaded with the file picker, by dropping it on the page, or with
`?run=<name>.json` for a file placed next to the page.

- The state on every view is the engine's event log replayed up to a chosen step (`ui/src/lib/replay.ts`, a pure
  function with tests). At the last step it must equal `person_case_links`; where it does not, every view says so.
- Views: overview (suspicion against proof level with both accusation thresholds, person network, persons found
  against requests), case file per person (evidence chain, exoneration tests, the open probability calculation, the
  amount formula, accept or reject by the auditor), next request and why, request ledger with the cap, event log,
  checked and cleared with a separate error queue, report export (HTML, Markdown, decisions as JSON).
- Every statement opens its source (file or document ID, locator, verbatim quote) in a panel that also lists where
  else that source is cited. No number is made up in the UI: figures come from the run file, and the arithmetic an
  auditor would redo (odds times ratios, sum of the cited ledger lines) is shown next to them and compared.
- The auditor's decisions stay in the browser, can be exported, and never change an engine figure. The UI cannot
  send a request or an accusation.

```bash
cd ui
npm install
npm run dev      # http://127.0.0.1:5173
npm test         # replay, calculations, and every view rendered on synthetic runs
npm run build    # static files in ui/dist; `npm run preview` or any static file server shows them offline
```

## Setup

```bash
uv sync
uv run pytest
```

## Partner technologies

To be documented as each one is wired in: Google DeepMind (Gemini), ClickHouse, Gradium, Tavily, Vonage, Aikido.

## Disclosure

- The code in this repository was written during the hackathon, starting Saturday 28 November 2026 after the opening.
  The commit history on GitHub shows the times.
- Prepared before the event and brought along as general tooling: the project instructions in `CLAUDE.md` (the
  working rules and build order) and the request-guard hook with its settings file. Before the event the author
  also practised on Cortea's public July 2026 practice dataset; no code or data from that practice is in this
  repository.
- The code is written by Claude Code (Anthropic) under the author's direction.

## License

MIT
