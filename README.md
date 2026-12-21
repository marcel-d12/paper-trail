<p align="center">
  <a href="https://youtu.be/cNMWIujyPIc"><img src="docs/video-thumb.jpg" alt="Paper Trail: watch the two-minute demo" width="820"></a>
</p>

<p align="center">
  <a href="https://youtu.be/cNMWIujyPIc"><b>Watch the demo (2 min)</b></a> ·
  <a href="#result-the-track-leaderboard">Result</a> ·
  <a href="#how-it-was-built">How it was built</a> ·
  <a href="#the-calculation">The method</a> ·
  <a href="#run-it">Run it</a> ·
  <a href="#partner-technologies">Partner technologies</a>
</p>

# Paper Trail

**An investigation tool for auditors that reads a company's entire ledger, picks the few documents worth
requesting, and names a person only when a document proves it.**

Built solo in about 26 and a half hours at BIG BERLIN HACK (28 and 29 November 2026, Berlin) for the Cortea
track "Audit Clue: Who Cooked the Books?". The code was written by Claude Code under the direction of
[marcel-d12](https://github.com/marcel-d12), who set the method, split and reviewed the work, and on the Final
released every request and sent every accusation himself.

**Demo video (2 minutes):** [on YouTube](https://youtu.be/cNMWIujyPIc), and as a file in this repository:
[`docs/paper-trail-demo.mp4`](docs/paper-trail-demo.mp4). About half of it is a screen recording of the tool on the
Final case, the rest explains the method. The narration is spoken by Gradium.

| Result on the Final case | |
|---|---|
| **People found** | 16 of 20, each accused at proof level 4 (two independent sources agree) |
| **Wrong accusations** | 0 |
| **Document requests** | 151 units[^units] |
| **Track leaderboard** | row 3 of 13 teams; the leaderboard ranks by found minus wrong, ties broken by fewer units ([details](#result-the-track-leaderboard)) |

| At a glance | |
|---|---|
| **Data** | 1.08 million ledger lines over 13 months and 95 record files, loaded into ClickHouse and reconciled |
| **Method** | 30 SQL rules give candidates; suspicion (Bayes odds) ranks the next request; a proof table decides whom to accuse |
| **The auditor** | releases every request and every accusation; everything up to the ranked proposal runs by itself |
| **Built** | solo, 240 commits from Saturday 11:14 to Sunday 13:51, 676 tests; code by Claude Code ([how](#how-it-was-built)) |
| **Partner technologies** | ClickHouse, Google Gemini, Tavily, Gradium, Vonage Verify |

## Result: the track leaderboard

The organisers published a leaderboard for the Final case of the track ([audit-clue.exe.xyz/leaderboard](https://audit-clue.exe.xyz/leaderboard),
tab "Final", read on 29 November 2026; this project is the team "Paper Trails"). It ranks by people found minus
wrong accusations, and breaks ties by fewer units. Paper Trail is in row 3 of 13:

| Row | Found (of 20) | Wrong | Units | Units per person found |
|---|---|---|---|---|
| 1 | 19 | 0 | 410 | 21.6 |
| 2 | 16 | 0 | 119 | 7.4 |
| **3 (Paper Trail)** | **16** | **0** | **151** | **9.4** |

The leaderboard's definitions: *found* means the person is right and at least one cited ledger entry is part of
what they did; *wrong* counts accusations of people who were not responsible, or without an entry from their case;
a *unit* is one transaction ID requested. Six of the 13 teams had at least one wrong accusation. The order is the
leaderboard's, not an award: the track prize was decided by the organisers' own judging and went to another team.

[^units]: The leaderboard counts 151 units. Our own request ledger counts 152: one request was logged as sent and
    never answered, and the ledger counts it as used. That request is most likely the whole difference. Earlier
    versions of this README gave 152.

## How it was built

One person and coding agents, from the first commit after the opening to the submission: 240 commits from
Saturday 11:14 to Sunday 13:51. Claude Code wrote the code, apart from the contributions of a second coding
assistant listed under [Disclosure](#disclosure). The author decided what to build, in which order and in which
sessions, reviewed what came back, and on the Final released every request and every accusation. What the
repository shows of that way of working:

- **Written rules instead of ad-hoc prompts.** [`CLAUDE.md`](CLAUDE.md) holds the hard rules every session works
  under (requests are the scarce resource; suspicion is not proof; every candidate gets an exoneration test; the
  model reads, the math decides; everything is replayable), the build order, the author's decisions as he took
  them, and a runbook rewritten through the night and the Final ("State on Sunday 05:00", "What the final's first
  two hours taught"), so that a fresh session starts from the current state. The first version of the rules and
  the request-guard hook were prepared before the event ([Disclosure](#disclosure)).
- **Parallel sessions against a fixed contract.** The data contract ([`contract/schema.json`](contract/schema.json),
  every change logged in [`CONTRACT.md`](CONTRACT.md)) was committed in the first hour. The interface, the partner
  modules, a red-team test bed, the benchmark and an inference library were built on branches of their own and
  merged into `main` (10 merge commits). The red-team session saw only the track description and the contract,
  never the detection code.
- **Guardrails in code, not in trust.** Exactly one module ([`sampling/client.py`](sampling/client.py)) knows the
  API address, and it refuses to send without an explicit approval flag. A Claude Code hook
  ([`.claude/hooks/guard-sample-api.sh`](.claude/hooks/guard-sample-api.sh)) blocks any shell command of an agent
  that addresses the API host or the cockpit's send endpoint, and any agent command that would send an accusation.
- **Three gates for every engine change:** the test suite (676 tests), the practice acceptance (offline, exactly
  the five people the practice API confirmed) and the synthetic benchmark. During the Final every engine change
  went through a worktree and the three gates, and the Final's run was rebuilt offline with the new code and
  compared link by link before the server was restarted.
- **A second opinion where a mistake costs most.** In the night a second coding assistant reviewed the proof table
  and the cockpit. Its fixes, among them ten closed paths to a false accusation, were taken over only after the
  three gates, with corrections where the benchmark showed a loss.
- **What was turned down became a rule.** On the practice case 36 calibration questions went to the organisers'
  practice API, 11 of them controls expected to fail; 28 came back "not established", and they are the reason for
  the proof table and the list of innocent twins below. What the Final taught became new proof rows, each with a
  test and its innocent twin next to it.

## What it does

![The workflow end to end: load, rules, rank, read, prove, decide, with the two gates where the auditor decides](docs/workflow.jpg)

1. **Free data first.** Ledger and company records are loaded into ClickHouse and reconciled (row counts, balance,
   trial balances, every total the client's own records state). 30 rules, one SQL file each, turn them into
   candidates. Every signal cites its physical ledger line with the verbatim text and carries its own exoneration
   test. A rule never names a culprit.
2. **One request at a time, ranked.** Each open case has a suspicion (prior odds times named likelihood ratios,
   shown as a calculation). Cases of one kind learn from each other: every answer moves the whole family. The
   queue ranks by expected persons per unit, weighted by damage, and draws a stop line where the next request is
   no longer expected to pay for itself.
3. **Documents are read by code.** HTML, CSV and PDF text become labelled fields with file, line and verbatim
   quote. A vision model is used only for what code cannot read (scans, photos), and a value from a picture counts
   only if it equals a ledger amount or stands in a second, independent read.
4. **Proof is a table, not a score.** For each kind of case one row says when the innocent explanation holds,
   when it is refuted, and otherwise that it is undecided. A person reaches proof level 3 only when the innocent
   explanation is refuted *for that person*.
5. **The human stands at the gate.** Spending a unit and accusing a person are the two decisions the auditor
   takes; everything up to the ranked proposal runs by itself. Every statement in the interface opens its source
   with the passage marked.

![The auditor's inbox: a proposed accusation, the timekeeper and the next request, each with its sender and its buttons](docs/cockpit.jpg)

## Three decisions that shape it

**Suspicion and proof are two separate measures.** Suspicion comes from the free data and steers the next
request. Proof comes only from requested documents and decides whom to accuse. Both are computed and plotted
against each other for every person; an accusation needs both thresholds.

![Suspicion from 0 to 100 percent steers the next request; proof level from 0 to 4 decides whom to accuse](docs/two-measures.jpg)

**An act in one's role is not guilt.** This is what the practice case taught, and it is the centre of the proof
table. Overriding a duplicate check, releasing a billing hold, setting up a payee and paying it, approving one's
own entry under a delegation: all of these were on file for people the organisers' practice API did *not* hold
responsible. Every confirmed person had both an act and, on the same person, a tie or a contradiction:

| Confirmed on the practice case | The act | The tie or contradiction, from a document |
|---|---|---|
| General ledger accountant | wires to a payee outside the supplier list, self-approved outside the workflow | the payee's account is her own payroll account |
| General ledger accountant | wires to another such payee | the approval is recorded by himself in the finance manager's name; the payee's address is not the registered one |
| Department manager | bank notices that switch two unrelated suppliers to one account | the account holder is his partner, at his home address; second invoices of the same amounts were paid there |
| Department manager | 19 expense claims just under the second-approval threshold, in odd amounts | the claims we requested state more than their receipts |
| HR business partner | created an employee record paid far above every peer | the salary goes to an account held by his partner, at his home address |

**Every candidate gets an exoneration test, and cleared cases stay visible.** Almost every real pattern has an
innocent twin with the same ledger footprint. The twins we met and can now tell apart, each by one document:

| Looks like | Is innocent when |
|---|---|
| Supplier paid within days | the order and the supplier master state 5-day terms (11 suppliers) |
| Employee tied to a supplier | the interest stands in the register of disclosed interests before the supplier was taken on, even when the supplier is paid into the employee's own account |
| Invoice entered twice | the supplier bills each stage at the same amount and is paid into its own account, or the duplicate was voided |
| Pay after a final pay | a rehire, a withdrawn resignation, a severance agreement or a leave payout is on record and equals the net payments to the cent (8 of 8 cases) |
| Pay into somebody else's account | two employees of one household share an account and a home address |
| Claims just under the threshold | round daily allowances that need no receipt |
| Invoice without shipment | an advance-billing contract; the incentive statement shows the target met without it |
| Credit notes after year-end | goods returned, no bonus rests on the credited invoices |
| Undeclared shareholder of a supplier | the shareholder is on no order document: a tie without an act |

## The calculation

No number in the tool is a model's opinion. Each one is a product of named factors from `config/engine.json`, and
the case file shows the factors next to the result.

![Two measures per person and case: suspicion as posterior odds, and the queue ranked by expected persons per unit down to a stop line](docs/explainer-method.jpg)

**Suspicion** of a person in a case is prior odds times likelihood ratios: one ratio $\Lambda_r$ for every rule
that flags the case in the free data, later one ratio $\Lambda_d$ for what each requested document shows.

$$
O \;=\; O_0 \prod_{r} \Lambda_r \prod_{d} \Lambda_d ,
\qquad
p \;=\; \frac{O}{1+O}
$$

| Factor | Value |
|---|---|
| prior odds $O_0$ | 0.05 |
| rule: recurring payee outside the usual channel | 40 |
| rule: payee not in the supplier list | 0.5 |
| the pattern repeats (three or more flagged entries) | 2 |
| document ties the counterparty to the person | 30 |
| document refutes the innocent explanation | 34 |
| document names the person in a routine role only | 0.5 |
| documents do not name the person | 0.3 |
| document shows the innocent explanation | 0.05 |

A recurring payee that is not in the supplier list, with three wires flagged: $O = 0.05 \cdot 40 \cdot 0.5 \cdot 2 = 2$,
so $p = 2/3$. That steers the next request. It accuses nobody: an accusation needs proof level 3 as well, and
proof comes from documents only.

**What the next unit is worth.** For an open case with suspicion $p$ and $k$ earlier answers that decided nothing,

$$
E \;=\; p\,\delta^{k} ,
\qquad
\text{score} \;=\; (E + b)\,w ,
\qquad
w \;=\; \min\!\Big(3,\ \max\!\Big(1,\ \big(\tfrac{\text{damage}}{\text{median damage}}\big)^{0.25}\Big)\Big)
$$

with $\delta = 0.5$. $E$ is the number of persons one more request is expected to prove; the queue is sorted by the
score, and the tool stops proposing where $E < 0.15$ (the stop line). The bonus $b = 0.5\,\sigma_f$ goes to kinds of
case nobody has asked about yet and is gone with the first answer.

**What a kind of case has taught.** Every kind $f$ holds a Beta belief that starts at the mean its rule ratio
implies, with the weight of four cases, and counts every answer: a confirmed case adds one to $\alpha$, a cleared
or fruitless one adds to $\beta$.

$$
\mu_f \;=\; \frac{\alpha}{\alpha+\beta} ,
\qquad
\sigma_f \;=\; \sqrt{\frac{\mu_f\,(1-\mu_f)}{\alpha+\beta+1}} ,
\qquad
\Lambda_f \;=\; \frac{\mu_f^{\,\text{after}}/(1-\mu_f^{\,\text{after}})}{\mu_f^{\,\text{before}}/(1-\mu_f^{\,\text{before}})}
$$

After each answer the unanswered cases of the same kind are multiplied by $\Lambda_f$: three look-alikes in a row
push a kind below the stop line, one confirmed case lifts all its siblings. The longer derivation, with what is
assumed and what is not guaranteed, is in [`docs/METHODS.md`](docs/METHODS.md).

## Results

### Practice case (does not count; used to calibrate)

One company, 107,930 ledger lines, six people to find.

- **Five of six people are confirmed** by the organisers' practice API, each with the entries that belong to the
  act (5 of 5, 19 of 19, 7 of 8, 8 of 42 and 9 of 9 cited entries matched). The sixth is not found.
- **The engine reproduces these five and nobody else** from the documents on disk: five persons at proof level 4,
  no further draft (`uv run python -m engine.pipeline practice --no-download --skip-load`).
- **Left to itself it needs 12 requests for the five.** Replayed from an empty ledger over the answers on disk
  (`evaluation/replay_practice.py`), the engine's own choices draft all five confirmed people by request 12 and
  nobody else, and stop at 32. The rule weights were counted on this same case, so this is an in-sample figure.
- **77 entries requested** (one unit each, about ten documents per entry), most of them to tell look-alikes
  from real cases. One of the last showed a second employee record created by a person already confirmed; the
  mark that found it in the free data (a new joiner paid the same amount to the cent every month, in a title
  where nearly everybody else's pay varies, without a single expense claim) is now part of the rule, and the
  engine ties the answer to the record's creator by itself.
- **The practice API was used as a measuring instrument.** Its answer says whether a named person is responsible
  for at least one cited entry. We asked 36 questions, each marked as a calibration probe in its reasoning text and
  built by code (`engine/probes.py`, specs in `evaluation/practice_probes*.json`): 11 of them control questions
  the tool expected to fail. 28 came back "not established". They are the reason for the two tables above. One
  accusation the engine drafted by itself was also wrong (the undeclared shareholder); the proof table was changed
  after it. Nothing of this kind exists for the Final: there every request and every accusation is released by
  the auditor.

### Final case

One manufacturer, 1.08 million ledger lines over 13 months, 20 people to find. The API gave no feedback during the
Final. The track leaderboard published after the event counts all 16 accusations as found and none as wrong
([Result](#result-the-track-leaderboard)); the figures below come from our own run.

![Persons accused against documents requested on the Final, with random picks among the flagged entries as the baseline](docs/explainer-result.jpg)

- **16 of 20 people accused, each at proof level 4** (two independent sources agree). One accusation per person,
  all 16 recorded by the API and all 16 counted as found on the leaderboard. Four people were not found.
- **151 units on the leaderboard, 152 by our own request ledger** (the author's cap: 120 at the start, raised to
  160 during the run). 151 requests were answered, with 1,569 documents. One was logged as sent and never answered;
  our ledger counts it as used, and it is most likely the difference to the leaderboard. That is 9.4 units per
  person found by the leaderboard's count, 9.5 by ours.
- **Persons against requests**, from the event log: the first person stood above both thresholds after 5
  requests, the fourth after 34, the eighth after 71, the twelfth after 123, the sixteenth after 148.
- The rules flagged 1,203 cases in the free data, touching 142 of 224 employees. **120 cases were asked about.**
  In 39 a person stands above both thresholds, 43 were cleared by a document and stay in the cleared list with
  the reason, 38 are undecided.
- The requests ended at 11:13 because the time was up, not because the queue was empty: 69 proposals were still
  above the stop line.
- The author released every request in the cockpit (single entries, or a budget of units with a limit per kind
  of case) and sent every accusation himself from its briefing sheet.

What the 16 accusations rest on. In each, documents show an act and, on the same person, a tie, a benefit or a
contradiction:

| What the documents show about one person | People |
|---|---|
| Entered an employee record that is paid far above its peers; the pay goes to an account whose holder is not the employee but the spouse of the person who entered it, or somebody at that person's home address | 4 |
| Released an invoice without shipment themselves; their own incentive target is met only with it (two of the five surfaced through credit notes after year-end) | 5 |
| Filed expense claims that state more than their receipts | 2 |
| Took a supplier on, ordered from it and accepted the deliveries themselves, past the stores log; the supplier's account is keyed with the person's home address | 1 |
| Asked accounts payable in writing to pay suppliers' invoices to another account; its holder is the person's spouse | 1 |
| A recurring payee is the person's own company; the approval is recorded in another person's name | 1 |
| Moved costs into fixed assets by override, with no capital request; their own profit target is met only with them | 1 |
| Asked in writing for a stock count to be raised; their own stock target is met only with the raised count | 1 |

What the Final taught:

1. **The clerk who keys is the trap.** One clerk keyed three suppliers' payments to one private account, and the
   assistant had already called the clerk proven. That was taken back before anything was sent: a mail filed with
   another entry of the same scheme showed that a manager had asked for the payments in writing. A written request
   is the act of its sender. The clerk stays undecided. The manager was accused once a personnel file tied the
   account to the manager's household. Read the mails of all entries of a scheme, not of one.
2. **Three kinds of case were new:** costs moved into fixed assets by journal, a stock count raised on request, a
   sale without shipment. Each got its row in the proof table from the documents, with a test and with its
   innocent twin next to it (a capital request with the assets in the register, a unit correction decided openly,
   a bill-and-hold contract). Every change went through the three gates (test suite, practice acceptance,
   synthetic benchmark), and the Final's run was rebuilt offline with the new code and compared link by link
   before the server was restarted.
3. **Read the rare sentences of the correspondence first.** Nine in ten mails are routine templates. With names
   and numbers masked, the sentences that occur once or twice said who had asked for a payment to be redirected,
   who had asked for count totals to be raised and who wrote that nothing ships (`engine/clues.py`).
4. **A layout the practice case never used hides facts without any error.** Personnel files without a
   first-level heading left three people tied to nobody until 09:16. A contract that clears a case arrived as a
   table inside a PDF and was read as plain lines. `engine.doc_check` shows the symptom; reading one file by hand
   shows the cause.
5. **A budget per kind of case spends units on siblings.** 29 requests went to the pay rule (four people) and 21
   to recurring payees (one person; the rest cleared or undecided, for example membership dues approved in the
   workflow). After the first hour it is cheaper to name the entries to ask than to release a budget.

Read and not accused: a buyer behind split orders (an act without a tie on file; the personnel file was not
requested), interests declared late by people who are on no order document (a tie without an act), and a
unit-of-measure correction on a stock count that the controller decided openly. Nobody was accused on a kind of
case without a tested row in the proof table.

### Synthetic companies with known truth

Six companies with hidden fraud and decoys, written by a separate session that saw only the track description and
the data contract, never the detection code (`evaluation/`). 31 culprits in total. All strategies use the same
reader and proof code; only the choice of requests differs.

| Strategy | Culprits found | False accusations | Unsupported | Requests | Requests per culprit found |
|---|---|---|---|---|---|
| Paper Trail (rules, ranking, stop line) | 9 of 31 | 0 | 0 | 102 | 11.3 |
| Paper Trail, ignoring the stop line (to the cap) | 12 of 31 | 0 | 0 | 354 | 29.5 |
| what-if: Paper Trail with the suspicion threshold at 50 % (proof threshold unchanged) | 9 of 31 | 0 | 0 | 102 | 11.3 |
| diagnostic, not a strategy: the entries behind the proving documents, taken from the truth | 12 of 31 | 0 | 0 | 29 | 2.4 |
| same requests, accuse the name on the ledger lines | 6 of 31 | 123 | 61 | 102 | 17 |
| random sampling of the ledger | 0.8 of 31 | 0 | 0 | 352.4 | 440.5 |
| monetary unit sampling of the ledger (ISA 530) | 0.8 of 31 | 0 | 0 | 330.5 | 413.1 |
| random among the flagged entries | 10.4 of 31 | 0 | 0 | 355.6 | 34.2 |
| by amount among the flagged entries | 9.1 of 31 | 0 | 0 | 352.1 | 38.7 |

(Regenerated on Sunday morning with the configuration used on the Final: proof level 3 and a suspicion of at
least 50 %. With the 90 % used until then the first row read 6 of 31 with the same 102 requests; the what-if row
is kept and now equals the first. The full report with the curve per number of requests and the reason for every
culprit not found is `evaluation/RESULTS.md`.)

The honest reading: the tool is precise and not yet complete. It accuses nobody wrongly, where accusing the name
on the ledger lines produces false accusations by the dozen, and it finds more per request than random or monetary
unit sampling. It misses most culprits of this harder generator, for the reasons listed per culprit in
`evaluation/RESULTS.md`.

### Scans and photos

Measured on 25 rendered and degraded pictures of five practice documents and on the five real photographs the
practice case returned (`evaluation_vision/RESULTS.md`): on sharp pictures 193 of 196 usable fields were exactly
right, 3 were the first line of a longer value, none was wrong, and all 36 amounts were read exactly. Blurred
pictures are the danger: there the model invented names, digits and dates, and two reads agreed on some of them.
A sharpness measure in code therefore reports such a picture as unreadable before anything is sent.

### Size

A ledger of 1.08 million lines loads in about 100 seconds plus 65 seconds of checks; the rules take about 30
seconds and the export 8. The request loop after that needs no database. The run file is rebuilt from files after
every answer: on the Final, with more than a hundred answers on disk, that took half a minute until three caches
were added during the run, and 15 to 24 seconds after.

## Run it

```bash
uv sync                                              # Python 3.12; installs four dependencies from the lock file
uv run pytest -q                                     # 676 tests, about 90 seconds; without CLICKHOUSE_HOST the database tests skip

uv run python -m engine.pipeline practice            # download the free data, load, check, rules, run file
uv run python -m server --dataset practice --readonly   # cockpit on http://127.0.0.1:8765/, case files under /ui/
```

One command runs the whole pipeline on a new dataset folder without code changes: file names are resolved
tolerantly, accounts and journal sources are mapped to roles by what they do, thresholds are read from the
company's own records, and a rule whose inputs are missing reports "not testable" instead of failing. With
`--fresh` the free files are fetched again and compared by content with the ones on disk: identical files change
nothing, changed files start the dataset anew and keep the old folder aside. Keys are read from environment
variables only (`CORTEA_TOKEN`, `CLICKHOUSE_*`, `GEMINI_API_KEY`, ...).

The cockpit has four modes. **Mock** (default) uses its own ledger and cache; nothing leaves the machine.
**Rehearsal** (`--rehearsal`) is a mock that answers from the documents already on disk, from an empty ledger, so
the whole flow can be practised offline. **Read-only** shows the real state with a transport that refuses every
call. **Live** talks to the counted API and prints a PIN in the terminal; a send needs the interface switch on,
an entry from the ranked queue, the PIN and the auditor's click. Budget mode is the second degree of autonomy:
the auditor releases a number of units and a limit per kind of case, and the cockpit sends the top entry, reads
the answer, re-ranks and repeats until the budget is used, the limit of every kind is reached, the stop line is
reached or something fails. After every answer the run file is rebuilt from files alone. A budget requests
documents only; it never accuses.

Accusations are drafted by the engine (`data/<dataset>/accusation_drafts.json`) from the facts and the cited
documents, and sent by the auditor alone. There are two ways and no third: from the briefing sheet of the
cockpit (behind the same gates as a request, and only after the auditor has typed the person's employee number;
for the counted API this way is switched on in the config, and a second switch adds four eyes: a one-time code
that a second person received by SMS for exactly this draft), or from his own terminal:

```bash
uv run python -m engine.accuse data/final --person <employee number>     # shows the draft; nothing is sent
```

## How the units are protected

Exactly one module knows the API address (`sampling/client.py`). It stores every answer on disk and never asks for
the same transaction ID twice, appends every request to a ledger before it is sent (time, entry, reason, what was
expected, what the documents showed), enforces a hard cap, sends an idempotency key, and refuses to send anything
without an explicit approval flag. A Claude Code hook blocks any shell command that addresses the API host or the
cockpit's send endpoints (requests, budgets and accusations alike), and any agent command that would send an
accusation. An accusation the API refused does not stand and is offered again; one that left without an answer is
never repeated blindly but settled against the API's own list. Tests and development run against a mock with the
same interface.

## The interface

**The cockpit is an inbox.** Its first screen, "Your decisions", holds one card for each thing that needs the
auditor, sorted by urgency: what blocks a send (interface off, PIN, cap), a proposed accusation, the report on an
answer, the timekeeper, the next request. Every card names its sender, gives one sentence of reason and carries
its own buttons. Everything else (the whole queue, documents, proof per person, rules, data checks, metrics)
folds into one line each and opens in place. A bar that stays on screen names the next step and the units left.

- **Briefing.** A proposed accusation or request opens as one sheet in the order an auditor reads it: the case,
  what the documents show with a link from every quote to its original, the innocent explanation and whether it
  is refuted, the open calculation of the suspicion, the draft as it would be sent, the decision. A quote that a
  model read from an image is marked: open that original first.
- **Timekeeper.** It counts down to the day's milestones and, when the requests above the stop line would not
  fit, suggests budget mode: but only after the first answers were read one by one.
- **Ask.** A question typed into the page reaches the assistant in the terminal together with what the auditor
  is looking at; the answer appears on the page. It is an explanation, never evidence, it stays out of the run
  file and the report, and a question never sends a request or an accusation.

![One decision on one sheet: the case, the documents with their quotes, the innocent explanation, the draft](docs/briefing.jpg)

`ui/` holds the case files and the replay (React, TypeScript, Vite; no backend, no CDN, nothing sent anywhere). It
renders one run file in the data contract (`contract/schema.json`, `CONTRACT.md`).

- Every view is the engine's event log replayed up to a chosen step, so a run can be stepped through without
  network. At the last step the replay must equal the engine's state; where it does not, every view says so.
- Overview: persons on the two axes suspicion and proof level with both thresholds, the person network (who
  approves whose postings, who is tied to which counterparty), and the curve of persons found against requests.
- Case file per person: the evidence chain, the exoneration tests, the probability as an open calculation
  (folded behind one line: it steers the next request and is never proof), the amount as a formula over cited
  ledger lines, accept or reject by the auditor.
- Next request and why, the request ledger with the cap, the cleared list with a separate queue for mere errors,
  report export (HTML, Markdown, decisions as JSON).
- Every statement opens the original document with the cited passage marked, next to everything else the tool
  states on the strength of that passage.

![The original document with the cited passage marked](docs/source.jpg)

![The case files: persons proven, units used, cases cleared, and the event log replayed step by step](docs/overview.jpg)

## Partner technologies

| Partner | Role in the tool | Module |
|---|---|---|
| **ClickHouse** | The free data lives in it: about a million ledger lines, the company records, every rule as one SQL file, the matrices of who approves whom and who pays whom. | `engine/load.py`, `engine/rules.py`, `rules/*.sql` |
| **Google Gemini** | Reads what code cannot read (scans, photos) as fields with verbatim text and may answer "unreadable"; code decides what counts. A second pass argues the innocent explanation for an accusation and names the document that would refute it. On the Final, 18 of the 1,569 documents were pictures or scans that code could not read (expense receipts, supplier invoices): 13 were read in one batch the author started by hand, 1 came back "unreadable", 4 arrived after the batch and were not sent. | `partners/gemini_reader.py`, `engine/vision_batch.py` |
| **Vonage Verify** | Four eyes for an accusation sent from the cockpit: with `cockpit.accuse_four_eyes_sms` on, it also needs a one-time code that a second person received by SMS for exactly this draft; a code for one draft releases no other. Off by default. A mock or a rehearsal simulates the code and sends no SMS. | `partners/vonage_verify.py`, `server/app.py` |
| **Tavily** | Searches the standard setters' own sites for the auditing standard each finding type cites (for example ISA 240). The export writes an address next to the standard in every case that cites it, and the case file shows it: the standard itself where the search found it, otherwise the setter's own page or publication on exactly that standard. News, proposals and pages on several standards are no source; a standard without such a page carries no address. Only the name of a standard leaves the machine. | `partners/tavily_standards.py`, `engine/export.py` |
| **Gradium** | Speaks the narration of the demo video. The module also turns a spoken question into text and an answer written by the engine into speech; that part is not wired into the cockpit. | `partners/gradium_voice.py` |

The four modules in `partners/` share four rules (`partners/_common.py`): each can be switched off and then
answers "not available" without stopping the run; nothing is sent without an explicit approval, and sending a
document to a model provider counts as a send; every answer is cached so the demo replays offline; no key is
written anywhere. Status on Sunday morning: Gemini has read practice documents live and Gradium speaks the narration of the video
(every answer is cached). Tavily has answered ten searches live, one per standard the rules cite: for three the
standard itself was among the results, for five the setter's page or publication on that standard, and two
(ISA 500, ISA 520) have no page of their own among the results and carry no address.
Vonage has sent and confirmed one code live; in the cockpit the code stays switched off until the author turns it on.
On the Final, Gemini read the pictures and scans after the author's go for that dataset; no other provider
received a document of the Final.

## APIs, frameworks and tools

| Layer | What is used | Where |
|---|---|---|
| Language and packaging | Python 3.12, `uv` with a lock file, `pytest` | `pyproject.toml`, `uv.lock`, `tests/` |
| Database | ClickHouse (cloud or local) through `clickhouse-connect`; every rule is one plain SQL file | `engine/db.py`, `engine/load.py`, `rules/*.sql` |
| Document reading | `pypdf` for PDF text and tables, the standard library for HTML and CSV | `engine/documents.py` |
| Data contract | JSON Schema, checked with `jsonschema` | `contract/schema.json` |
| Server | Python's standard library (`http.server`); no web framework | `server/app.py` |
| Interface | React 18, TypeScript, Vite, Vitest; the cockpit is one HTML page without a build step | `ui/`, `server/cockpit.html` |
| Cortea "Audit Clue" API | free downloads of ledger and records; `POST /api/{dataset}/pbc` for documents (metered); `GET /api/{dataset}/usage`; `POST /api/{dataset}/accuse` | `sampling/client.py` and nowhere else |
| Google Gemini API | reads scans and photos into fields with verbatim text (pictures are prepared with `pillow`); the defender pass | `partners/gemini_reader.py` |
| Tavily Search API | the public source of each auditing standard a finding cites | `partners/tavily_standards.py` |
| Gradium speech API | text to speech for the narration of the demo video; speech to text for a spoken question | `partners/gradium_voice.py` |
| Vonage Verify API | a one-time code by SMS for a second person before an accusation leaves the cockpit | `partners/vonage_verify.py` |
| Demo video | OBS Studio for the screen recording, pycairo and LaTeX for the animated explanations, ffmpeg for the cut | not part of the repository |

## Where things are

| Path | What |
|---|---|
| `sampling/client.py` | the only door to the counted API: cache, ledger, cap, approval gate |
| `engine/load.py`, `engine/load_checks.py` | loader and reconciliations, role mapping of accounts and sources |
| `rules/*.sql`, `engine/rules.py` | one file per criterion, each with its exoneration test |
| `engine/documents.py`, `engine/facts.py` | the document reader and the facts (what a document says literally, plus cross-checks computed by code) |
| `engine/proof.py` | the table of innocent explanations and the proof level per person and case |
| `engine/inference.py`, `engine/priority.py` | the calculations: odds and ratios, family learning, ranking, stop line |
| `engine/export.py`, `engine/replay.py` | the run file in the data contract, and the replay rule as code |
| `engine/pipeline.py`, `engine/accuse.py`, `engine/probes.py` | one command for a dataset; accusation drafts; calibration questions for the practice case |
| `engine/clues.py`, `engine/doc_check.py`, `engine/sanity.py` | reading aids on files only, none of them decides anything: the rare sentences of the correspondence and private details that recur across documents; answers compared with a profile of the practice documents; one screen of checks on the free data |
| `server/` | the local cockpit and the source viewer |
| `ui/` | the auditor's front end |
| `evaluation/`, `evaluation_vision/` | synthetic companies with scorer and baselines; the vision measurements |
| `docs/METHODS.md`, `docs/RELATED_WORK.md` | the mathematics with its limits; what the literature says about it |
| `ledger/requests-live.jsonl` | every request and every accusation, with the reason before and the outcome after |

## Limits

- One practice company is a small sample. The likelihood ratios are counted where a count exists and guessed
  elsewhere; the file says which is which (`config/engine.json`). Ratios are multiplied as if the rules were
  independent, which they are not.
- On the Final the leaderboard counts all 16 accusations as found and none as wrong. It gives counts per team,
  so this repository holds no per-person answer key. Four people were not found, and 69 proposals above the stop
  line were never asked.
- The suspicion ranks, it does not count. When the requests on the Final ended, the unasked cases below the stop
  line still summed to about 31 expected persons by the tool's own figure, in a case with 20 people of whom 16
  were already accused. The figure is far too high: the ratios are not calibrated.
- The proof rows learned on the Final (costs moved into fixed assets, a stock count raised on request, a sale
  without shipment, a payment redirected on written request) rest on a handful of answers from one company. Each
  has a test and passed the three gates; beyond the leaderboard's count, none has been checked against an answer
  key.
- Split orders still have no row in the proof table: the Final showed an act without a tie on file. Drifting
  prices were never met. Such cases stay undecided rather than being decided by an invented test.
- A document layout the reader has not seen can hide a fact without any error. `engine.doc_check` warns about a
  label that is gone or new; it does not repair the reader.
- The ledger shows who keyed an entry, not who sat at the keyboard. An accusation maps the user ID to an employee
  from the staff records as an explicit, cited step.
- Real handwriting and multi-page scans are not measured.

## Disclosure

- The code in this repository was written during the hackathon, starting Saturday 28 November 2026 after the
  opening. The commit history shows the times.
- Prepared before the event and brought along as general tooling: the project instructions in `CLAUDE.md` (working
  rules and build order) and the request-guard hook with its settings file. Before the event the author also
  practised on Cortea's public July 2026 practice dataset; no code or data from that practice is in this
  repository, and nothing is copied from any other repository.
- The request-guard hook was extended during the event: it also blocks the cockpit's send endpoint and any agent
  command that would send an accusation.
- On the practice case, which does not count, documents were requested by the coding agent within unit budgets the
  author released, and calibration questions were sent by a watcher the author started himself, with a budget and
  an end time. On the Final neither exists: the author releases every request and every accusation himself.
- The free downloads of the Final case already answered on Saturday evening, before the announced start. We
  noticed it at 23:12, told the organisers at 23:38, prepared with the free data overnight, and sent no document
  request and no accusation before Sunday 09:00.
- A second coding assistant, run by the author in a separate folder, wrote one additional synthetic test company
  during the event. It had read this repository, so that company is used as test data only and is not counted as
  an independent evaluation.
- In the night before the Final the same second assistant reviewed the proof table and the cockpit; its tests
  are in `tests/` (`test_review_findings.py`, `test_cockpit_safety.py`), its fixes were taken over only after
  three gates (the test suite, the practice acceptance, the synthetic benchmark), with corrections where the
  benchmark showed a loss. A second session of the main assistant wired the partner modules in a folder of its
  own; both were merged after the author's yes.

## License

MIT
