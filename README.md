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
