# The two-minute video

The video is the submission and is judged first. It may show whatever explains the product; the tool does not have
to run live within the two minutes. Recorded on Sunday from about 11:30 on the results of the Final case.
Everything in angle brackets is filled in from the Final run; nothing else needs to change.

Recording: the cockpit at `http://127.0.0.1:8765/` and the case files at `http://127.0.0.1:8765/ui/`, both served
by `uv run python -m server --dataset final --readonly` (read-only: nothing can be sent while recording). Browser
at 1440 px width, zoom 110 %. Spoken text about 270 words.

The voice is Gradium's text to speech (`partners/gradium_voice.py`). The five passages that do not depend on the
Final are recorded (`video/*.wav`, not in the repository): 16.1 s, 14.1 s, 16.4 s, 21.6 s and 4.0 s, together 72 s.
That leaves about 45 s for the case (shot 4) and the Final numbers (shot 6):

```bash
uv run python -m partners.gradium_voice say "<text>" --out video/4-case.wav --approved-by-marcel
```

| Time | On screen | Spoken |
|---|---|---|
| 0:00 to 0:12 | The cockpit, the line "Data collected" opened (`<n>` ledger lines, all checks ok), then the title with the logo. | An auditor has a million ledger lines and may ask for the paperwork behind a few of them. Every request costs a unit, and every wrong accusation counts against you. Paper Trail chooses the few, and names a person only when a document proves it. |
| 0:12 to 0:30 | Cockpit, the line "Rules" opened: the rules with candidates, cleared and open; one rule opened: its criterion and the innocent explanation it tests. | It loads the whole ledger and the company's own records and runs thirty rules. A rule never names a culprit. It produces candidates, each with its own test for the innocent explanation, each cited to the ledger line. |
| 0:30 to 0:48 | `/ui/` overview: persons on the two axes. Then the cockpit's inbox: the card "Request planner asks for 1 unit" with "Why this entry" opened (the calculation), and the stop line in the queue. | Two measures, never mixed: suspicion steers the next request, proof decides whom to accuse. The suspicion is a calculation you can redo by hand. The queue ranks requests by expected persons per unit and draws the line where asking stops paying. |
| 0:48 to 1:18 | The card "Case officer proposes an accusation: `<person A>`", then "Open the briefing and decide": the sheet with the case and the documents. Click "open the original, passage marked": the document opens with the passage marked. Second click: the second document. | The documents are read by code, with file, line and the words themselves. Here `<act, in one clause>`. And here `<tie or contradiction, in one clause>`. An act and a tie on the same person: the innocent explanation is refuted. Every sentence opens its source with the passage marked. |
| 1:18 to 1:38 | `/ui/`, "Cleared and errors": three entries opened one after the other. | Most of what looks like fraud is not. A supplier paid into an employee's account: the interest was declared before the supplier was taken on. Pay after a final pay: a severance agreement, equal to the cent. On the practice case the organisers' API rejected twenty-five of our test questions. Those rejections became this list. |
| 1:38 to 1:54 | The cockpit's bar (units used, proven) and the line "Metrics and curve" opened: persons proven against requests made. | On the Final: `<n>` people accused, each at proof level three or four, with `<m>` units. `<k>` cases stay open, and the tool says why. The auditor released every request and sent every accusation himself. |
| 1:54 to 2:00 | Logo and one line. | AI supports. Auditors decide. Paper Trail. |

## Shots to prepare before recording

1. Cockpit with the Final loaded, scrolled to the top; the lines "Data collected", "Rules" and "Metrics and curve"
   opened once beforehand, so that they open at a click.
2. The briefing sheet of person A (the card "Accuse ...?", then "Open the briefing and decide"): a case with a
   clear act and a clear tie, proof level 4. Do not scroll to the send box while recording.
3. The source view of the two decisive documents of that case (the links "open the original, passage marked").
4. `/ui/`, "Cleared and errors", with one cleared case of each kind that occurs in the Final.
5. The cockpit after the last request. The question box can be hidden for the recording ("hide this box").

## If the Final yields little by 11:30

The same script works on the practice case, where five of six people are confirmed by the organisers' API: the
bank notices that switch two suppliers to the account of a manager's partner are the clearest case to show. Say
openly that the pictures are from the practice case and give the Final numbers as they stand.
