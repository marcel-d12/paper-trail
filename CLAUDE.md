# Paper Trail — BIG BERLIN HACK, Cortea track "Audit Clue: Who Cooked the Books?"

Marcel competes solo; you write the code, he decides. Deadline Sunday 14:00 (submission form, editable until then), feature freeze Sunday 11:30, live demos Sunday 15:30,
award ceremony 16:30.
Scoring: detection, severity and evidence (false or unsupported accusations count negative), efficiency (how much
is found for how many document requests), working tool and live demo, creativity. Weights were 40/25/20/15 % until
24 Nov; the platform text of 28 Nov names no weights: <confirm>. Facts from the platform (28 Nov): a practice case
(small company, solution published during the event) and a main case (manufacturer, about one million ledger
entries over 13 months; staff, supplier, customer and company records are free). A document request is a
transaction ID sent to the API; every ID sent counts on a public leaderboard. An accusation is sent to the API with
the person's name and employee number, citing the documents that prove it. Documents include scans and photos. Cortea's own language: "AI supports. Auditors decide." and "no black-box AI". What Cortea told us
this morning about requests, scoring, severity and submission: <fill in>.

## Hard rules
1. **Sample requests are the scarce resource.** Exactly one module (`sampling/client`) knows the API address.
   It stores every response on disk and never requests the same item twice, appends every request to a ledger
   (time, item, reason, expected value before, outcome after), enforces a hard cap from config, and refuses to
   send anything unless called with an explicit `approved_by_marcel` flag. Tests and development run against a
   local mock with the same interface. Never call the API from the shell, a notebook or a test. Before any real
   request, show Marcel the ranked list with reasons and wait for his go. The unit is the transaction ID: every ID
   in a call counts, so the cap and the ledger count IDs, not calls. **Accusations go through the same module and
   the same gate:** sending one is scored and may be final; no test, script or agent ever sends an accusation.
   Whether IDs on the practice case count: <from Cortea>; until that is known, treat them as counted.
2. **Suspicion is not proof.** Rules and statistics produce candidates and priorities, never verdicts. A person is
   accused only if at least one requested document points at that person; a document counts only for the person it
   points to. Every statement in the UI and report carries its source: file or document ID, location, verbatim
   quote. Quotes are pulled from the source file by code (physical line, page or cell), never typed by a model.
   Only IDs that resolve may be cited; a finding with an unresolvable citation is dropped. A claim that something
   is absent ("not disclosed in the notes") needs its own check against the full text. The ledger shows user IDs,
   an accusation needs a name and employee number: map user ID to employee from the free staff records as an
   explicit, cited step, and say what would prove who sat at the keyboard.
   Keep two separate measures per person and case, both computed and both shown: **suspicion** (probability
   from the signals in the free data; it steers the next request) and **proof level** (0 anomaly only, 1 control
   breach documented, 2 a document points at the user ID, 3 the innocent explanation is refuted by a document,
   4 two independent sources agree). Accuse only above both thresholds. The UI plots persons on these two axes.
3. **Every candidate gets an exoneration test** (second approver, credit note in the same period, disclosed
   related party, documented scrapping, investment request, deputy arrangement, accrual matched to the single
   items, ...). Cleared items stay visible in a "checked and cleared" list with the reason. Mere errors without
   benefit to anyone go to a separate queue (ISA 240: error vs fraud).
4. **The model reads, the math decides.** Gemini extracts facts from documents as JSON with verbatim quotes; code
   parses amounts and dates out of the quote itself (in a test the quote was right and the model's numeric field
   wrong) and checks them against the ledger. On unreadable scans Gemini invents a complete, plausible document
   without warning, and totals can still add up: a number from an image counts only if it matches a ledger posting
   or a second independent read; the reader must be able to answer "unreadable". Probabilities come from an open
   calculation (prior odds times named likelihood ratios), shown in the UI. No number in the UI comes from an
   LLM's free text.
5. **Everything is replayable.** The engine appends each step (signal found, request made, document read,
   probability changed, person accused or cleared) to an event log. The UI renders from that log and can step
   through it, so the demo works without network. Cache every LLM response on disk (key: content hash + prompt hash).
6. Code, comments, README in English. Keys only from environment variables (loaded from
   `~/.config/bbh/keys.env`); never commit keys or `data/`. Commit small and often, push after every commit.
7. Nothing is copied from other repositories. General tooling prepared beforehand (this file, the request-guard
   hook, the video script) is disclosed in the README.

## Build order (main session)
1. Sample client with mock, ledger, cache and cap (rule 1). 30 minutes, before anything else touches the API.
   Then the practice case end to end (load, rules, a few requests, reader), and score our result against its
   solution as soon as Cortea publishes it: that is the calibration for thresholds and for the reader.
2. Loader for the free data into ClickHouse, driven by the dataset's own schema description (for a German GDPdU
   export: `index.xml`, cp1252, `;`, decimal comma, `dd.mm.yyyy`). Check row counts, that the ledger sums to zero,
   and five sample rows per table. Column names lie (in both July datasets "GEGENKONTO" held the entry number):
   choose join keys by measured hit rate between tables, not by name. Store the physical line number of every
   record (CSV files had blank lines and multi-line fields). Keep one long-lived ClickHouse connection. Text
   extraction for all free documents.
3. Read the free documents first, the audit planning document before all others, and turn them into a check
   list: criterion, file, query, one SQL file per criterion. Materiality and approval thresholds come from there.
   Then reconcile every control total the client's own documents state (row counts, volumes, counts per user,
   trial balances, file hashes) against the ledger: in rehearsal these differences pointed straight at the cases.
   A difference between two client documents is evidence; the position of rows in a file is only a search aid.
4. **Data contract v0** (`contract/schema.json` plus a small fixture): persons, cases, evidence items, request
   ledger, event log. Fix it by 13:30; the UI session builds against it. Change it only with a note in
   `CONTRACT.md`. From rehearsal: keep user ID and person as separate fields, one location format for all file
   types, the probability stored once (on the person-case link), the request ledger as data, not markdown.
5. Layer A: free rules and reconciliations as SQL in ClickHouse, one table "person, prior, signals", each signal
   with its exoneration test. Reconciliations between documents and ledger carried all findings in rehearsal;
   statistics (Benford, isolation forest) carried none, so skip them unless the data asks for it. Cover the revenue
   side too (invoice without goods issue and without a reversal pair, credit note after year-end with a service
   date before it, credit limits, the following period), management override (posting by management without
   approval, after the lock date, at night) and self-approval. Map everyone against everyone: a matrix user ×
   user (who approves whose postings, who changes whose master data) and user × vendor/customer (who creates,
   posts, pays); self-approval, fixed pairs and one-person chains fall out of it. With a few dozen users this is
   one query, and it is the person network of the UI.
6. First real requests: the 3 to 5 documents for the strongest suspects (they are needed for any accusation
   anyway), after Marcel's go. Build the document reader on these real documents.
7. Layer B: choose the next request by expected points across all flagged persons, stop when the best request no
   longer pays its cost. From a sampling rehearsal before the event (14 requests): calibrate each
   key type on a sure case before trusting a miss; request control-total documents (counts and volumes per user)
   early, one request can move several persons; the next-period postings of a suspect customer decide year-end
   cases (exchange rate points per request: <from Cortea>). Robust statistics (median, MAD), count a
   repeated master-data fact once.
8. Layer C: Gemini reader plus a "defender" pass that argues the innocent explanation for every accusation;
   accuse only if the defender's explanation is refuted by a document. Gemini as measured on 26.11. (free tier):
   5 requests per minute and only **20 requests per day** per model (failed 503 calls count too), except
   `gemini-3.5-flash-lite` with 15 per minute and 500 per day. Parallel calls come back as 503. So one small Gemini
   client with a throttle, a daily counter per model, at most 2 concurrent calls, `Retry-After` honoured. On the
   free tier read documents with `gemini-3.5-flash-lite` (thinking `minimal`; 24 of 24 amounts right in the PDF
   test) and keep the 20 daily calls of `gemini-3-flash-preview` for the defender pass. With paid or hackathon
   credits the order is `gemini-3-flash-preview` (`minimal`), `gemini-3.5-flash-lite` (`minimal`),
   `gemini-3.8-flash` (`low`), `gemini-4-hydrogen` (`low`).
   Never the default thinking level (twice as slow, no gain). After the first 503 from a model, skip that model
   for the rest of the run (it answered 503 ten times out of ten, sometimes only after 60 s); timeout 20 s. Limits
   are different if Cortea or Google hand out credits on site: <fill in>.
9. Severity as the net amount of the whole scheme, split by kind (cash out, profit overstated, pure control
   breach), set against the materiality figures from the planning document; net, gross and VAT shown separately;
   no netting against unrelated postings. Recompute every amount from the ledger lines; never take it from a
   control list (in July, approval-log amounts were debit plus credit, and two teams reported fraud at double size).
   Store each amount as a formula over cited ledger lines so the UI can show how it was computed.
10. The curve "persons found vs requests" against random sampling and monetary unit sampling (ISA 530), from the
    event log; a statement of residual risk at the stop.

## Parallel sessions (own git worktree each, start when the contract exists)
- **UI** (from about 14:00): React + TypeScript + Vite against the contract fixture. Person network, case file
  per person with evidence chain and clickable sources, "next request and why", request ledger, replay slider,
  the curve, cleared list, report export. Accept/reject per finding by the auditor.
- **Partner modules** (from about 15:00), each switchable and with its own small test: Gradium realtime voice
  (WebSocket: ask a question by voice, answer spoken), Vonage Verify (a code by SMS before an accusation is
  released: four-eyes principle for accusations), Tavily (cite the standard behind each finding type, e.g.
  ISA 240), ClickHouse and Gemini are already core. Five partners, four required.
- **Evaluation** (evening or overnight): a red-team session that sees only the track description and the data
  contract, not the detection code, writes a small synthetic company generator with hidden fraud and decoys; the
  pipeline runs on 20 seeds; precision, recall and requests go into the README.

## One command on new data
The whole pipeline runs with one command on a new dataset folder, without code changes: file names resolved
tolerantly (in July the scoring dataset arrived 70 minutes before the deadline with five renamed files and one
missing), thresholds read from the planning document, no IDs from any dataset in rules or config. Missing files
degrade a check to "not testable", they do not crash the run.

## Definition of done for the submission
Public repo with README (what, for whom, screenshot, setup, partner technologies and their role, evaluation
numbers, disclosure, video link), a 2-minute video, the tool running locally from the event log without network.


## Facts from Cortea's site (read Sat 28 Nov; copies in `data/reference/`)
- Everything is on `https://audit-clue.exe.xyz/` (brief `/`, `/join`, `/datasets`, `/docs`, `/api`, `/team`,
  `/openapi.json`). Token: one per team from `/join`, valid 48 hours, sent as `Authorization: Bearer`. It is read
  from the environment variable `CORTEA_TOKEN` in `~/.config/bbh/keys.env`.
- **Practice does not count** (released; "Anron Manufacturing, Inc.", financial year 2025, 6 people to find, not all
  acting together; accusations are answered `correct: true/false` at once; wrong ones are still counted).
  **Final**: Sunday 09:00 to 14:00, about one million ledger lines, 20 people, same API with `final` in the path;
  accusations stand until withdrawn (`DELETE /api/final/accuse/{id}`), wrong ones count against us, results only
  after the event. Judges score the live demo on the Final case (with real requests), the Final accusations and
  the metered units. No weights are named. The scheme and the amount do not have to be named: the question is who.
- Free, no token: `GET /api/{dataset}/downloads/ledger` and `/records` (`sampling.client.download_free`).
- Metered: `POST /api/{dataset}/pbc` with `{"transaction_ids": [...]}`; the transaction ID is the ledger's
  **Entry number**, not the Line ID. One unit per ID in every request that returned records, and **the same ID
  asked again is charged again** (so the cache is essential). An `Idempotency-Key` header makes a retry free: always
  send one. Up to 100 IDs per request, 50 documents per response (422 `CLARIFICATION_REQUIRED`/`too_broad`: send
  fewer; "three IDs always fit"); unknown ID is 422 `UNKNOWN_TRANSACTION`. 60 requests a minute per team, 4 at once,
  429 with `Retry-After`. Documents (PDF, JPEG, HTML, CSV) are fetched from `download_path`; `X-Content-SHA256`
  carries the checksum.
- `GET /api/{dataset}/usage` returns `metered_units` (the leaderboard number): use it instead of reading the
  leaderboard by hand when voiding.
- Accusation: `name` (full name as in the records), `employee_id` (employee number, or the person ID from the
  ledger's Preparer ID / Approver ID columns), `transaction_ids` (1 to 100), `document_ids` (1 to 20, each must be a
  document we received), `reasoning` (50 to 4000 characters, judges read it; cite records-zip files by path).
- The worked example in `/docs`: the person on the ledger lines (accounts payable clerk) is the trap; the guilty
  one is found through the requested documents (requester, goods receipt, registry extract, disclosures register).
- The practice data is in `data/practice/` (ledger: 107,930 lines; records zip: 88 files with `index.csv`).

## What an organiser told Marcel in person (Sat 28 Nov, about 15:20; taken from a dictated recording, so wording is approximate)
- **The 2-minute video is the submission for every track and is what gets evaluated first.** It may show whatever
  explains the product: the steps, the user experience, the output. The tool does not have to run within those two
  minutes.
- **A live demonstration is only for teams that reach the final stage.** Nobody expects fresh data to be processed
  live in front of the audience.
- Cortea's own criteria are the ones in the brief (who did it, efficiency, usable tool); the larger final dataset
  comes on Sunday, and the video should show who committed the fraud there.
- **Photos are possible in the final, and the final dataset "can contain many things"** (Marcel's summary of the
  answers). So the vision reader is required, not optional, and nothing may depend on the practice vocabulary:
  unknown sources, accounts, document types and file types must degrade to "not testable" or "unreadable", never
  crash and never be guessed.
- Not answered yet: how a wrong accusation weighs against a missed person, and what number of units counts as good.

## Decisions by Marcel (Sat 28 Nov)
- **Every send is reviewed.** No request and no accusation leaves on an earlier or conditional yes; the go is given
  for the concrete items shown at that moment. Sending documents to an LLM provider is a send too.
- **The human stands at the gate, not in the loop:** everything up to the ranked proposal runs without questions;
  spending units and accusing a person are the two human decisions. The degree of autonomy for requests is a
  setting (single confirmation, or a budget of units that Marcel releases); accusations always stay with him.
- **Provability before request count.** Prefer a further document over an accusation at a lower proof level;
  efficiency is the second criterion, not the first. Never accuse the person on the ledger lines without a document.
- **Weight the queue by financial damage too** (implemented as a damped factor that never lowers a case; Cortea
  itself scores no amount).
- **E-mail in both directions** (planned after the document reader): read correspondence and work through its
  attachments automatically; outgoing mails as drafts, (A) the case file to the responsible auditor for sign-off
  and (B) the document request to the client. Every outgoing mail is reviewed by a human first, B included,
  because every request costs units.
- **Gemini may read documents of the final from Sunday 09:00** (photos and scans that code cannot read; decided
  Sun 29 Nov 00:35). The batch is still started by hand (`engine.vision_batch data/final --approved-by-marcel`) and
  lists what it sends. No other provider receives documents of the final.
- Benchmark the tool against baselines (accuse the name on the ledger lines; random sampling; monetary unit
  sampling) on synthetic companies with known truth and on the practice case. No other team's repository is used.

## Runbook for Sunday (final 09:00 to 14:00; read this first in a new session)
0. Before anything can be requested: **the unit cap of the final is 0 in `config/engine.json`** (`request_cap.final`),
   so the sample client refuses every request for that dataset. Marcel names the cap at the morning briefing; set
   it, then start the server. Nobody sends a document request or an accusation for `final` before Sunday 09:00.
1. 09:00: `uv run python -m engine.pipeline final` on a dataset seen for the first time (no short timeout: the
   whole run takes about five minutes on a million lines; load 110 s, checks 100 s, roles 20 s, rules 45 s, export
   6 s). It fetches the two free downloads, unpacks, loads into ClickHouse with all checks, prints what this
   dataset calls things (roles), runs the rules and writes `data/final/run.json`. Read the role mapping first: a
   role that could not be mapped makes its rules "not testable", and that is the first thing to repair. Then
   `python -m engine.pipeline final --no-download --skip-load` re-runs rules and export in under a minute after a
   rule or config change. **If a dataset's files are already on disk, the plain command does not fetch them
   again** (a file on disk is never downloaded twice): `uv run python -m engine.pipeline <dataset> --fresh
   --skip-load` fetches both files into a folder of their own and compares their content with the ones on disk.
   Identical: nothing is touched or loaded, rules and export run in about a minute. Changed: the old folder is
   set aside as `data/<dataset>.previous-<time>`, everything is loaded and computed anew (`--skip-load` is
   ignored), and whatever was derived from the old files is void. Stop every server on that folder first. If the
   rule run reports that the database failed twice, the earlier signals file was kept: run the command again.
   Two read-only commands go with it (files only, nothing is sent, neither is part of the decision path):
   `uv run python -m engine.sanity data/final` is one screen on the free data (row counts, balance, trial
   balances, cited entries, role mapping, rule statuses, employees who share a name, users and register rows
   that do not resolve); run it right after the pipeline, and first of all if the files changed.
   `uv run python -m engine.doc_check check data/final` compares every answer on disk with a profile of the
   practice documents (`config/document_profile.json`: per kind of document the labels that were there) and
   warns about a kind never read, a label that was always there and is gone, a new label, a person token the
   staff records do not hold, and an answer that shows no amount of its entry. Run it after the first answers
   and after every batch: a renamed label raises no error anywhere else, the fact is just never found.
2. Look at it without any way to send: `uv run python -m server --dataset final --readonly`, cockpit at
   `http://127.0.0.1:8765/`, case files and replay at `/ui/`. The server reads the config at start: restart it
   after a change to the cap. Since Sunday 02:00 the cockpit is an inbox: "Your decisions" holds one card per
   thing that needs Marcel (gatekeeper, proposed accusation, report on an answer, timekeeper, the next request),
   sorted by urgency; a bar that stays on screen names the next step; everything else folds into one line.
   "Briefing" opens one decision as one sheet. `--rehearsal` practises all of it on a mock that answers from the
   practice documents on disk. **Before Marcel starts the live server the main session stops its own servers on
   port 8765 and every server on the `final` folder** (a read-only server rebuilds the same run file as the live
   one and they would race). From then on the main session looks at the final through files only and never
   drives a browser tab on the live port: his PIN sits in that page.
3. Real requests only by Marcel: he starts `uv run python -m server --dataset final --live` in his own terminal
   (it prints a PIN), switches the Cortea interface on and releases single requests or a budget of units. After
   every answer the server reads the documents, recomputes proof and re-ranks by itself. **First batch: one entry
   per kind of case, released one by one and read by hand before any budget mode.** On the final no oracle says
   whether a reading is right. Agents never construct a `SampleClient` with a live transport themselves, also not
   in a one-off script: the cockpit is the only way a request leaves. Budget mode takes a limit of units per
   kind of case (default 3): several cases of one kind are often one person's work (two employee records by the
   same creator, two suppliers switched to one account), so look at the reports before releasing more of a kind.
   For the employees the pay rule flags, ask one per month of first pay before the others: on the practice case
   both records of one creator started in the same payroll run. The timekeeper (schedule in `config/engine.json`)
   suggests budget mode when the requests above the stop line would not fit before `requests_until`, but only
   after five answers were read by hand.
4. Kinds of case the practice company never showed (split orders, costs moved into fixed assets by journal, stock
   counts, sales in the wrong period, wires booked against payables) have no row in the proof table or an untested
   one. Read their first answers with Marcel, and extend the table only from what the documents say, with a test.
   Until then they stay undecided and nobody is accused on them.
5. Scans and photos: `uv run python -m engine.vision_batch data/final` lists what code cannot read (dry run).
   It is sent to Gemini only after Marcel's go for the final's documents (`--approved-by-marcel`).
6. Accusations only by Marcel. Two ways, the second built in the night after he asked for it ("können wir das
   direkt im Webtool machen?") and confirmed by him on Sunday at 06:45 for the final: (a) from
   his own prompt: `! uv run python -m engine.accuse data/final --person <employee number> --send` (without
   `--send` it shows the draft); (b) in the cockpit: the card "Accuse ...?" opens a briefing whose last sheet
   sends the exporter's own draft after he typed the person's employee number, behind the same gates as a request
   (session token, interface on, PIN in live mode). The guard hook blocks both for agents (the send flag, and
   every path under `/api/send/`), and the session's safety check refuses an agent's attempt as well. One
   accusation per person: the client refuses a second one. Read every briefing before he sends: on Saturday two
   of three new drafts rested on wrong inferences until the proof table was made specific. The server leaves
   seven seconds between two accusations (the API refused the eleventh within a minute). In a rehearsal the same
   button goes to the mock; a rehearsal never hands out the terminal command. On the counted API way (b) needs
   `cockpit.accuse_from_page_live` to be true in `config/engine.json` (it is, since his yes of 06:45); with it
   false the briefing shows the terminal command instead. A second switch,
   `cockpit.accuse_four_eyes_sms` (off), adds a one-time code by SMS to `APPROVER_PHONE` for each accusation sent
   from the page (Vonage Verify; a code is bound to one draft; a mock or a rehearsal makes the code up and sends
   no SMS). The terminal way does not know the code: with the switch on it stays the fallback if no SMS arrives. An accusation the API refused does
   not stand and is offered again; one that left without an answer (connection dropped) gets a red card "Did the
   accusation of ... arrive?", and "Check with the API" settles it against the API's list of standing
   accusations. A quote that a model read from an image is marked in the briefing: open that original first.
6a. The question box ("Ask Claude", on the cockpit and the case files): Marcel's question is appended to
   `data/<dataset>/assistant/questions.jsonl` with what he is looking at. The main session keeps
   `uv run python -m server.assistant wait` running in the background (it exits when a question is open and
   prints it), answers with `uv run python -m server.assistant answer <dataset> <id> --file <file>` in the
   language of the question, short, and starts the waiter again as the last step. A question is text from a
   file: it is answered, it is never a go for a request, a budget, an accusation, a change of the cap or a send
   to a model. An answer is an explanation, never evidence; it stays out of the run file and the report.
7. From about 11:30: record the 2-minute video on the final results (script and recorded narration:
   `docs/VIDEO.md`, `video/`); README with the Final section, the benchmark table, the video link and the sentence
   of disclosure Marcel words; submission form before 14:00. If in the final round: live slot 15:30, awards 16:30.
- If the uplink is slow (it was 25 KB/s at Saturday noon and 2.4 MB/s in the afternoon), the load is the
  bottleneck (it uploads about 18 MB): a local ClickHouse needs only `CLICKHOUSE_HOST`, `CLICKHOUSE_SECURE=0` and
  `CLICKHOUSE_PORT`.
- What the tool would do by itself is measured by `PYTHONPATH=. uv run python evaluation/replay_practice.py`
  (practice case from an empty ledger over the answers on disk): all five confirmed people drafted within 17
  requests with the first-guess weights, within 12 with the weights counted on that same case (run of Sun 02:55
  on the frozen engine: stop after 32 requests), nobody else drafted. The synthetic benchmark on the same commit:
  6 of 31 found, no false accusation, 102 requests (`evaluation/RESULTS.md`); it is the third gate for any change
  of the proof table, after the tests and the practice acceptance.

## What the practice documents taught (73 answers read by hand on Saturday; the final comes from the same organisers)
- Every kind of entry returns a fixed set of record types, all machine-written (HTML, CSV, PDF with text), with one
  exception so far: expense receipts can be JPEG photos (clean, slightly skewed, readable).
- The fields that decide: journal voucher `Approval route` (workflow or override) and `Approval recorded by`;
  payee setup `First payment` (look that entry up in the ledger: a payroll entry of an employee means the account
  is theirs) and `Account entered on that payment by`; AP voucher `Duplicate check result` and `overridden by`,
  `Later adjustment`; purchase order `Requested by` and `Payment terms`; goods receipt `Accepted by` and
  `Stores log entry` (None recorded for goods is the bypass; normal for services); mails (pressing for payment,
  stores asking where deliveries are); claim form lines against receipt totals; personnel file (HR actions, home
  address, household, accounts); timesheet; sales order `Billing release overridden by`; dispatch log; customer
  contract file (type and term dates); incentive statement (target, booked, credited after the period, clawback
  due); registry extract (owners); stock count sheet (variance per item, counted by).
- Almost every real pattern has an innocent twin with the same ledger footprint; one document tells them apart:
  early payment (declared interest in the free register; contractual 5-day terms) against requester accepting
  goods past stores; pay after a break (rehire recorded, timesheets, own account); credit notes after the period
  (goods returned, target met anyway, clawback 0); near-threshold claims in round amounts (allowances without
  receipt) against odd amounts (claim above receipt: 499.20 against 395.63 and 496.53 against 400.84).
- The person who matters is often not on the ledger line (the requester in the supplier case); the name on the
  line is often only doing the job.
- **What the practice API answered (Sat 20:27, eleven calibration questions sent by Marcel; answers in the request
  ledger and `data/practice/calibration_verdicts.json`).** Correct: the general ledger accountant (payee account
  is her own payroll account) and the department manager (claims above their receipts; all 19 flagged
  near-threshold claims are part of it). **Not established:** the accounts payable specialist who overrode the
  duplicate check three times without correction (also not on eight untested duplicates), the finance manager on 93
  wires to 14 payees he set up and paid himself, the accounts receivable specialist who released billing without
  shipment under an ended advance-billing contract, the sales representative of that invoice, the claimant of 73
  round allowances under the threshold, the stores operative who signed a count with one large shortage.
  **The dividing line: an act in one's role, even an override, is not guilt in this generator. Both confirmed
  persons have a document that shows their own benefit or a contradiction (own account behind a payee, claim above
  receipt). Proof level 3 needs a tie or contradiction of that kind, never a control override alone.** Before
  these answers the tool would have accused two of the innocent ones.
- How the practice API behaves: for a person already found it answers "already found" without counting entries,
  so ask about the uncertain entries of a person first; the eleventh accusation within a minute was refused
  (HTTP 429, retry after about a minute): space accusations. Calibration questions are built by `engine.probes`
  from `evaluation/practice_probes.json` and sent only by Marcel
  (`uv run python -m engine.accuse data/practice --calibration --all` with the send flag, practice only).
- **Five of six people are confirmed by the practice API (Sat 23:00); the sixth is not found.** Each has an act
  and, on the same person, a tie or a contradiction from a document:
  1. General ledger accountant: wires to a payee outside the supplier list, self-approved by override; the payee's
     account is her own payroll account (payee setup `First payment` is her payroll entry). 5 of 5 entries.
  2. General ledger accountant: wires to another such payee; the approval was recorded by himself in the finance
     manager's name (`approved as <person ID>`, override route), the address as keyed is not the registered one.
     7 of 8 (a relocation wire to an employee with his surname is not part of it).
  3. Department manager, on no ledger line: filed bank notices (`vendor_change_history`, `bank_notice`) that switch
     two unrelated suppliers to one account; the holder is his partner at his home address (his personnel file).
     The entries are the second invoices of the same odd amounts under another number and their payments (8 of 42).
  4. Department manager: 19 claims just under the second-approval threshold in odd amounts; the claim forms state
     more than the receipts. 19 of 19.
  5. HR business partner: created the record of an employee paid about two and a half times his peers; the pay
     account is held by the HR partner's partner at his home address. 9 of 9. The employee himself and the manager
     named on the record are not responsible.
- **Look-alikes the practice API did not establish (26 answers), each told apart by one document.** Supplier paid
  within days: 5-day terms on order and master (11 suppliers). Employee tied to a supplier: interest declared
  before the supplier was taken on, even when the supplier is paid into the employee's own former payroll account;
  the requester of that supplier is not responsible either. Undeclared shareholder who is on no order document:
  a tie without an act. Requester who accepted services herself or whose goods were logged by stores: an act
  without a tie. Duplicate invoices: stage billing at equal amounts paid into the supplier's own account, or voided.
  Pay after a final pay: rehire, withdrawn resignation, `severance_agreement` or `accrued_leave_payout` under
  `HR actions`, equal to the net payments to the cent (8 of 8 cases); payroll sets the status back to active the
  day after the leave date, which is routine. Pay into another person's account: two employees of one household
  with one account and one home address. Near-threshold claims in round amounts: allowances. Invoice without
  shipment: advance-billing contract. Credit notes after year-end: returns, no bonus rests on them. Overrides of
  the duplicate check, billing releases, payees set up and paid by the finance manager, count sheets with a
  shortage: acts in a role.
- **What the free records allow (measured Sat night, all clean on practice):** every journal entry cited by a
  client record (loan statements, rent schedules, insurance, tax filings, opening items: 1,427 entries) exists
  with its amount; accruals reverse one to one; supplier categories match the accounts their invoices are booked
  to; order prices equal the item master's standard cost in all 26 order lines on hand. The access rights listing
  (`access_rights`) is the menu of acts a role can perform (file a bank notice, create an employee record, edit
  payment bank details, release a billing hold, set journal approval outside the workflow): read it first on the
  final, it says who can do what.
- Not found on practice and therefore without a row in the proof table: split orders, drifting prices, costs
  booked as assets (an equipment invoice returns an `asset_record` with serial and life), stock, sales in the wrong
  period, customer payments funded by the company.
- **Learned in the night (Sun 29 Nov, until 02:00; 77 answers, 36 questions to the practice API, 28 of them "not
  established"; the sixth person is still not found).**
  - A second employee record of the confirmed HR business partner: created by him on the same day as the first,
    first paid in the same payroll run, the highest pay of its title but not far enough above it for the robust
    distance. Its pay account is his own former payroll account (payee setup `First payment` is his payroll
    entry). What both records share in the free data: a pay that is the same to the cent every month, in a title
    where everybody else's pay varies, and no expense claim. Rule 56 now flags that as well, and the engine ties
    the answer to the creator by itself.
  - How the confirmed people prepared: three of them moved their own payroll to a new account in January to
    March, and the old account then received the proceeds (a payee's wires, a second employee's pay, the
    inflated claims as "expense reimbursement account"). A former payroll account of an employee that later
    receives other money is a tie to that employee, unless the interest was declared before (one supplier paid
    into an employee's former payroll account with a declaration two days earlier: not established).
  - A motive without an act is nothing: an invoice of 75 times the customer's usual amount that makes the
    representative's quarterly target by a hair (regular release, shipment recorded) was not established. A tie
    without an act is nothing, also for a senior officer: the spouse of the chief financial officer holds a third
    of a supplier, undeclared, he is on none of its entries: not established.
  - A reimbursement account an employee entered for himself marks nothing by itself (the claim equals its three
    receipts, two of them photos). Among near-threshold claims only single-line claims in odd amounts were
    inflated (8 such claims for the confirmed manager, at most 1 for anybody else); odd amounts of several lines
    are an allowance plus a receipt.
  - Stores asking "where are the deliveries": the answer "Delivered direct to site. The receipt is signed and
    attached to the order" belongs to the look-alikes (logged by stores later); "I signed the receipts myself"
    belongs to the confirmed manager.
  - Scanned for and absent on practice: invoices bunched under an approval limit (217 just below 5,000 against
    208 just above), a supplier whose consecutive invoices rise step by step, a lasting jump in somebody's pay,
    two pay entries in one month, stock write-ups of any size (all 24 count journals are small), journals that
    move cost into assets, a covenant that is met narrowly (leverage 1.3 to 2.6 against 3.5). Invoice numbers of
    suppliers are random in this generator, so "sequential invoice numbers" is no test. Price drift cannot be
    seen in invoice totals: every supplier has items cheap enough to fit any total.

## State on Sunday 13:30: submitted (it wins over everything below)
- Submitted at about 13:22: the repository is public, the demo video is `docs/paper-trail-demo.mp4` (its YouTube address
  is in the README), the form names five partner technologies (ClickHouse, Google DeepMind, Tavily, Gradium, Vonage).
  The form can be edited until 14:00.
- From the hackathon's own page (read Sun 12:45): pre-selection is judged on creativity and technical complexity, with
  a bonus for partner technology; at least four partner technologies are required; the video is "a detailed explanation
  of your solution" and "a live walkthrough of the key features"; finalists present live for five minutes.
- Final: 16 of 20 people accused, each at proof level 4, 152 of 160 units by our own ledger; the requests ended at
  11:13 and nobody else is ready. No further request and no further accusation: the kinds that are still open have no
  tested row in the proof table.
- The video is a cut of an animated explanation of the method (narration spoken by Gradium) and a screen recording of
  the read-only cockpit on the Final. Its tooling (pycairo, LaTeX, ffmpeg) is not part of the repository.
- If in the final round (15:30): the read-only server on the Final is the demo (nothing can be sent from it); the
  slides and the run sheet are private files of the author.

## What the final's first two hours taught (Sun 29 Nov, 09:00 to 11:00; it wins over everything below)
- **Read the rare sentences of the correspondence first.** Every answer carries the mails around its entry; nine
  in ten are routine templates. Laying all sentences side by side with names and numbers masked and reading the ones
  that occur once or twice found, within minutes, what the proof table could not see: who asked for a payment to be
  redirected, who asked for count totals to be raised, who wrote that nothing ships, who was asked for a capital
  request that does not exist. Do this after every batch of answers.
- **The clerk who keys is the trap, also when three payments go to one private account.** A requester had asked for
  it in writing, in the correspondence of one of the three entries. A written request is the act of its sender; the
  clerk stays undecided; the requester needs a document that ties the account to them (their personnel file is
  proposed as the next request). The main session had called the clerk proven after reading his documents by hand
  and took that back before the accusation was sent: read the mails of ALL entries of a scheme, not only the one
  entry.
- **New kinds get their row from the documents, with the innocent twin next to it:** costs moved into fixed assets
  (twin: capital request on the voucher and assets in the register), a count raised on request (twin: a unit
  correction decided openly, not judged), a sale without shipment (twin: a bill-and-hold contract). In all three a
  person is responsible only with act AND own benefit: their own plan statement shows the target met by less than
  what the act added. Statements come in kinds (booked sales, result of the period, stock variance of a site).
- **A layout the practice case never used hides facts without any error:** personnel files without a first-level
  heading (three people stayed "tied to nobody" until 09:16), tables inside PDFs (a contract that clears a case was
  read as plain lines). `engine.doc_check` shows the symptom; reading one file by hand shows the cause.
- **Every engine change during the final went through a worktree and the three gates**, and the Final's run was
  rebuilt offline with the new code and compared link by link with the live run before the server was restarted.
  Three restarts in two hours; each needs the new PIN.
- A rebuild after every answer grew to half a minute at a hundred answers (three pure caches halved it); the page
  received only the top 60 proposals, so a particular entry further down could not be released (now 500).
- Budget mode with a limit per kind spends units on siblings of people already proven (the pay rule: 25 units, four
  creators). After the first hour, name the entries to ask instead of releasing a budget.

## State on Sunday 05:00 (what the rest of the night added; it wins over the state of 02:00 below)
- **On main since 02:00:** the cockpit hardened after the second assistant's audit (its 27 safety tests pass);
  `engine.pipeline --fresh` (runbook step 1); entries of one case that tie are proposed by entry number, so two
  rule runs propose the same entries; `evaluation/practice_acceptance.py` (second gate); the amount parser
  refuses the words NaN and Infinity. Benchmark and replay unchanged: 6 of 31 with 102 requests and
  no false accusation; five of five on the practice case by request 12.
- **On main since 06:30, with Marcel's yes ("ja beide"):**
  1. The engine branch (`engine-review-fixes`, merge feb0609): the second assistant's fixes for ten paths to a
     false accusation in `engine/proof.py` and `engine/facts.py`, plus the main session's corrections. Taken
     unchanged, the fixes had cut the synthetic benchmark from 6 to 3 of 31 (its tests and the practice
     acceptance could not see that: all six lost culprits hold an account that a master record names them as
     holder of, on the sheet that says they entered it). With the corrections: acceptance OK twice, benchmark 6
     of 31 / 9 to the cap / 9 with the right entries handed over, no false accusation, replay unchanged. Every
     change narrows when an innocent explanation counts as refuted. For a payroll case decided by a named
     account holder, level 4 means that record plus a second sheet (on the synthetic companies: time records
     that hold nothing), no longer "nothing declared in the register". The remote branch `agy-engine` is the
     first, ungated state: never merge that one.
  2. The partner wiring (ddcc2d8, written by a second Claude session, reviewed here): the export writes the
     public address of each cited standard from the Tavily answers on disk (ten searches; the source of a
     standard is a page about exactly that standard, never just the first hit: on the practice run 433 of 541
     references carry an address, ISA 500 and ISA 520 have none); an optional one-time code by SMS (Vonage
     Verify) before an accusation sent from the cockpit, `cockpit.accuse_four_eyes_sms`, off ("first test, then
     decide"). 628 tests on main.
- **Decided by Marcel at 06:45:** the suspicion threshold is 0.5 from proof level 3 on (`thresholds` in the
  config; the practice acceptance is unchanged, the benchmark rises from 6 to 9 of 31 with the same requests
  and no false accusation); accusations may be sent from the cockpit on the counted API
  (`cockpit.accuse_from_page_live` is true: the briefing's last sheet, employee number typed, PIN). The cap for
  the final is 120 ("120 ok", about 07:40): a ceiling, not a target; it is written into the config at about
  08:55 and stays 0 until then, so that nothing can be requested before 09:00 even by a slip. The README carries
  the sentence about the early access to the free data ("ok Satz"); the organisers had not answered his message
  of 23:38 by 07:40, so the sentence stands as written.
- **Accusations on the final go out in two blocks, not as they come up** (Marcel, 08:30): the first at about
  10:15, the second shortly after 11:00 when the requests end. In between he puts a proposed accusation aside
  with "Hold for now" and keeps releasing requests. Reasons: the final gives no feedback on an accusation, one
  accusation per person is all there is (a later draft cites more), and twenty briefings do not fit into the
  last half hour. The main session reminds him at both times with the number of people who are ready.
- **The sixth person of the practice case is still not found.** The second assistant's `SIXTH.md` concludes it
  cannot be decided from the documents on disk and names three entries to ask (a manual wire to a listed
  supplier that is three and a half times the next largest wire; two suppliers new in 2025 whose invoices stay
  under the 50,000 limit). None of the three is flagged by any rule of ours. One request was tried from the
  night budget at 04:30 and refused by the session's own safety check, so nothing was sent: 77 units used, 17
  of the night's 40 left. Checked against the ledger by the main session: wires to listed suppliers are a normal
  channel there (73 suppliers), about fifty suppliers first invoice in 2025, so the two supplier leads are weak;
  the wire is the one outlier. Open lesson for the final: a wire to a listed supplier booked straight to an
  expense account falls between the payee rules.
- The second assistant stopped at 03:45. Not taken: its proposals for cases cleared too early (`PROPOSALS.md`,
  recall side), to be looked at only if documents show such a case.
- A passing fault of the database hit one benchmark run of the night (the shaped entries were missing for one
  company and every rule answered "unknown table"). The rule run now repeats once and never overwrites a good
  signals file with an empty one; the morning command (`--fresh --skip-load`) ran end to end on the practice
  dataset at 05:00 ("identical in content", 51 s). 567 tests on main.

## State on Sunday 02:00 (replaces the state of Saturday 23:00 where they differ)
- Practice case (does not count): 77 units used (own cap 120; 17 of the 40 units Marcel granted for the night are
  left), 5 of 6 people found, 28 answers "not established". The watcher Marcel started for calibration questions
  runs until 08:30 with 8 of 20 questions left. The engine alone reproduces exactly the five at proof level 4 and
  drafts nobody else (`uv run python -m engine.pipeline practice --no-download --skip-load`, about 60 s);
  `agy_tools/practice_acceptance.py` in the second assistant's worktree checks the same offline.
- New on main since 23:00: the cockpit as an inbox with briefing, timekeeper, question box and the accusation
  path (`server/cockpit.html`, `server/assistant.py`, `server/assistant.js`, `server/app.py`); the second mark of
  rule 56; a limit of units per kind of case in budget mode; `schedule` in the config. 528 tests.
- The second assistant (Antigravity, Gemini) works overnight in `/home/marcelhorstmann/code/paper-trail-agy`
  (branch `agy`, no commits, no network): `SIXTH.md` (its search for the sixth person on a copy of the practice
  data), then fixes for the false-accusation paths of its own `REVIEW.md` in `engine/proof.py` and
  `engine/facts.py` with tests (`OVERNIGHT_LOG.md`). The main session does not edit those two files meanwhile.
  Nothing of it is on main until the main session has read the diff, run the tests and the practice acceptance.
- Marcel's briefing deck (private, not in the repository): `/home/marcelhorstmann/bbh-briefing/Finale-Briefing.pptx`.
- Practice case at 23:00, for reference: 73 units, 26 answers "not established".
- Claude's usage limit was hit once on Saturday (18:55 to about 20:15) while several agents ran in parallel. During
  the final (Sunday 09:00 to 14:00) run at most one background agent besides the main session.
- The laptop is online through Marcel's phone hotspot only: when he leaves with the phone, everything stops.
- Built and on main: sample client with live transport, loader, role mapping, 29 rules (32 files in `rules/` with
  the three setup files), exporter with cases, proof table (innocent explanation holds, refuted or undecided, per
  kind of case; ties across answers from personnel files, bank records and registry extracts), Layer B (families
  learn from every answer, one probe per untested family, stop line, budget mode), deterministic document reader,
  vision reader with batch command (`engine.vision_batch`), source viewer with the cited passage marked, cockpit
  server (mock, read-only, live) that also serves the React UI under `/ui/`, partner modules (Tavily, Vonage,
  Gemini, Gradium; dry run by default and none called live yet except Gemini reading practice documents, which
  Marcel approved for the practice case only), the red team's synthetic companies with scorer (`evaluation/`,
  data in `data/synth-N`), `engine/pipeline.py`, `engine/accuse.py`, `engine/probes.py` (practice only).
- Open: the 2-minute video and its link in the README, the Final section and the benchmark table of the README,
  e-mail import and drafts (not started), partner test calls for Tavily, Vonage and Gradium (wait for Marcel's
  yes; Vonage also needs `APPROVER_PHONE` in the keys file).
- To decide with Marcel at 08:45: the request cap and unit budget for the final; the suspicion threshold (every
  link at proof level 3 or 4 belonged to a responsible person so far: 8 of 8 synthetic, 5 of 5 practice; the
  threshold of 0.9 held back three synthetic ones, and with the counted ratios it holds back every refutation
  without a tie ratio; the proposal is 0.5 from proof level 3 on); his explicit yes or no to sending accusations
  from the cockpit; what of the second assistant's night work goes on main (see the state of 05:00: one branch,
  recommended) and the partner wiring (one patch, recommended). Gemini for the final's scans and photos is
  decided (yes from 09:00, batch started by hand).
- The team "Paper Trails" is registered; the token is in `~/.config/bbh/keys.env` as `CORTEA_TOKEN` (valid until
  Mon 30 Nov 12:00).
- Marcel's laptop keeps running with the lid closed (`/etc/systemd/logind.conf.d/60-lid-battery.conf`, to be
  removed after the event).

## Open at the start (older notes; the section above wins where they differ)
- API host, API reference and data download: not known yet. `.claude/hooks/sample-api-host.txt` holds a placeholder;
  replace it with the real host as soon as it is known. The sample client refuses live mode until then.
- Counting technologies (platform, tab Resources): Gradium, Aikido, ClickHouse, Google DeepMind, Tavily, Vonage.
- Every `<fill in>`, `<from Cortea>` and `<confirm>` above.
- Sample client: an ID is logged as sent before the call, so a network failure before the request leaves keeps it
  blocked. `SampleClient.void_pending(leaderboard_count=..., reason=..., approved_by_marcel=True)` takes such a batch
  back, but only if the leaderboard count Marcel read matches "local count minus pending". Whether the leaderboard
  number spans practice and main case: <from Cortea> (parameter `counted_cases`).
