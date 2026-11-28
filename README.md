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
- `engine/load.py`: loads the free data (ledger and company records) into ClickHouse and reconciles it (row
  counts, balance, trial balances, references, measured join keys).
- `rules/*.sql` and `engine/rules.py`: the free rules, one SQL file per criterion, each with its exoneration test.
  A rule yields candidates, never verdicts. The case is the unit (a supplier, a payee, a customer, an employee,
  a site), and every signal cites its physical ledger line with the verbatim text, read from the file by code.
- `config/engine.json`: prior odds, one named likelihood ratio per rule, thresholds and the request cap. All of
  them are preliminary and uncalibrated until they have been checked against the practice case.
- `engine/export.py`: writes one run file in the data contract: cases, the open calculation per person and case
  (prior odds times named ratios), the cleared list and the ranked request queue. `engine/replay.py` is the
  contract's replay rule as code.
- `engine/documents.py`, `engine/facts.py`, `engine/proof.py`: the documents behind a requested entry are read by
  code, not by a model. The reader turns HTML, CSV and PDF text into labelled fields with their physical line and
  verbatim text; what code cannot read (an image, a PDF without text) is reported as unreadable and never guessed.
  Facts are what a document says literally (a person named in a role, an approval route of "override", a register
  without an entry) plus cross-checks against the free data that code computes and cites (the first payment on a
  payee account is the payroll entry of an employee). The proof level per person and case (0 to 4) follows from
  the facts alone, with the facts behind every step; a person named only in a routine role stays "on the lines".
  When both thresholds are met, the exporter assembles an accusation draft from the facts
  (`data/<dataset>/accusation_drafts.json`). Nothing sends it.
- `server/`: the local cockpit (127.0.0.1 only, reads files only). It shows the pipeline in order: interfaces,
  data collected, rules, LLM pre-assessment, request queue ranked by priority with the proof level and status of
  each case, confirmation, documents with the facts read from them, proof with the reason for every level, and
  metrics. The language-model stages are shown but not wired yet: a model is only needed for scans and images,
  and code computes whether something is proven.

## Setup

```bash
uv sync
uv run pytest

uv run python -m engine.load data/practice     # free data into ClickHouse, with checks
uv run python -m engine.rules data/practice    # signals with cited ledger lines
uv run python -m engine.export data/practice   # run file in the data contract
uv run python -m server                        # cockpit on http://127.0.0.1:8765/ (mock: nothing leaves the machine)
uv run python -m server --readonly             # the real request ledger and documents; every send is refused
```

The cockpit starts in mock mode with its own ledger and cache. `--readonly` shows the real state (what was
requested, what the documents say, who is proven) with a transport that refuses every call. `--live` switches to
the counted API and prints a PIN in the terminal; a send then needs the interface switch on, an entry from the
ranked queue, the PIN and the auditor's click, one transaction ID at a time. After a request has been answered,
run the exporter again: it reads the new documents and updates proof levels, the queue and the drafts.

## Partner technologies

Four partner modules live in `partners/`, each usable on its own. They share four rules (`partners/_common.py`):

- **Switchable.** `<PARTNER>_ENABLED=off` or a missing key turns a module off. A module that is off or cannot reach
  its service answers "not available"; it never stops the run.
- **Nothing is sent without an explicit go.** Every command line is a dry run that prints the exact request, with a
  placeholder where the key goes, unless `--approved-by-marcel` is given. In code a send needs
  `approved_by_marcel=True`. Sending a document to a model provider is a send too.
- **Every successful answer is cached** under `cache/<partner>/`, so the demo replays offline.
- **No key is written anywhere**: not to a cache file, not to a dry run, not to an error message.

Status: built against the public API documentation (read 28 Nov 2026) and tested offline with scripted answers and
all sockets blocked (`tests/partners/`). The first live call of each module is still to be approved.

- **Tavily** (`partners/tavily_standards.py`): finds the public source behind the auditing standard each finding
  type cites (the `-- standard:` header of its rule file, for example "ISA 240 (management override of controls)")
  on the standard setters' own sites, and fills `standard_refs[].url` of the run file from the cache. Only the name
  of a standard leaves the machine; anything that is not a standard named in a rule file is refused.
- **Vonage Verify** (`partners/vonage_verify.py`): the four-eyes step. Before an accusation is released, a code goes
  by SMS to the approver's phone (`APPROVER_PHONE`). The server then asks `allows(subject)`, which says yes until a
  stated time and only for what the approver was shown. A replayed verification is marked as such and releases
  nothing real.
- **Google Gemini** (`partners/gemini_reader.py`): reads what code cannot read, scans and photos. The model copies
  labelled values together with the printed line each stands on, and may answer "unreadable". Code keeps a field
  only if its value is an amount equal to a ledger amount, or if its whole quote stands in a second, independent
  read. The same client runs the defender pass: it argues the innocent explanation for an accusation and names the
  document that would refute it, in text and fact IDs, never a number. Calls are throttled per model (minute
  window, daily counter on disk, two at a time; a model that answers 503 is skipped for the rest of the run).
- **Gradium** (`partners/gradium_voice.py`): ask a question aloud and hear the answer. Speech to text for the
  question, text to speech for the answer; the answer itself is written by the engine. One-shot HTTPS by default,
  the realtime WebSocket endpoints with `GRADIUM_TRANSPORT=realtime` (this needs the `websockets` package).
- Still to be documented here: ClickHouse (already core: the free data and every rule run in it) and Aikido.

```bash
uv run python -m partners.tavily_standards --bare      # dry run: one search per standard
uv run python -m partners.vonage_verify start          # dry run: the SMS request
uv run python -m partners.gemini_reader probe          # dry run: the smallest Gemini call
uv run python -m partners.gradium_voice say "Test."    # dry run: the speech request
```

Environment: `TAVILY_API_KEY`; `VONAGE_API_KEY`, `VONAGE_API_SECRET` and `APPROVER_PHONE` (written as
+country and number); `GEMINI_API_KEY` (and `GEMINI_TIER=paid` with credits); `GRADIUM_API_KEY` (optionally
`GRADIUM_VOICE_ID` and `GRADIUM_HOST`).

## Disclosure

- The code in this repository was written during the hackathon, starting Saturday 28 November 2026 after the opening.
  The commit history on GitHub shows the times.
- Prepared before the event and brought along as general tooling: the project instructions in `CLAUDE.md` (the
  working rules and build order) and the request-guard hook with its settings file. Before the event the author
  also practised on Cortea's public July 2026 practice dataset; no code or data from that practice is in this
  repository.
- The request-guard hook was extended during the event: besides the API host it now also blocks any shell command
  containing `/api/send/`, the cockpit's send endpoint, so that only a click in the cockpit page can send a request.
- The code is written by Claude Code (Anthropic) under the author's direction.

## License

MIT
