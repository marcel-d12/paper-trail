# Vision reader: how well scans and photos are read

Measured on Saturday 28 November 2026 with documents of the practice case (fictional data from the organisers).
Marcel approved that these documents may be sent to Google Gemini for reading. Real calls made: **60**
(50 to `gemini-3.5-flash-lite`, 10 to `gemini-3-flash-preview`), all cached under `cache/gemini/` and
`evaluation_vision/work/cache_preview/`; every table below can be rebuilt without a single call.

## What was measured

- **Documents:** five of the documents we hold (journal voucher, change history, payee setup record, wire
  instruction, purchase order). The fields the deterministic reader takes from the original HTML or CSV are the
  truth: 77 fields.
- **Pictures:** each document rendered with headless Chrome, then degraded with Pillow.

| Picture | What was done to it | Edge strength (0 to 128) |
|---|---|---|
| clean | render at 1800 px width | 128 |
| mild | 80 % size, rotated 1.5 degrees, JPEG quality 70 | 128 |
| medium | 60 % size, rotated 3 degrees, blur 0.9, JPEG quality 45 | 100 to 127 |
| hard | 45 % size, photographed at an angle, rotated 4 degrees, blur 1.3, uneven light, noise, JPEG quality 30 | 47 to 58 |
| cut | the clean picture cut off through a line of text at about 60 % of its height | 128 |

- **Three sets per picture.** *raw*: every field the model returned in its first read. *confirmed*: fields whose
  value also stands in a second, differently worded read (or equals a ledger amount). *usable*: confirmed fields
  whose label both reads show next to the value; only these carry weight in facts and proof.
- **Verdicts.** *right*: label and value equal a truth field. *label wrong*: a true value under another label.
  *cut-off piece*: the value is a part of a truth value (the first line of an address block). *wrong*: the value
  stands nowhere on the document.

## `gemini-3.5-flash-lite`, sharpness gate off (what the model does by itself)

| Picture | Truth fields | Set | Returned | Right | Label wrong | Cut-off piece | Wrong | Truth fields found |
|---|---|---|---|---|---|---|---|---|
| clean | 77 | raw | 77 | 75 | 0 | 0 | 2 | 73 (95 %) |
| clean | 77 | confirmed | 74 | 74 | 0 | 0 | 0 | 72 (94 %) |
| clean | 77 | usable | 60 | 60 | 0 | 0 | 0 | 60 (78 %) |
| mild | 77 | raw | 79 | 74 | 0 | 3 | 2 | 72 (94 %) |
| mild | 77 | confirmed | 77 | 74 | 0 | 3 | 0 | 72 (94 %) |
| mild | 77 | usable | 67 | 66 | 0 | 1 | 0 | 66 (86 %) |
| medium | 77 | raw | 79 | 75 | 0 | 2 | 2 | 73 (95 %) |
| medium | 77 | confirmed | 76 | 74 | 0 | 2 | 0 | 72 (94 %) |
| medium | 77 | usable | 69 | 67 | 0 | 2 | 0 | 67 (87 %) |
| hard | 77 | raw | 70 | 39 | 2 | 1 | **28** | 39 (51 %) |
| hard | 77 | confirmed | 44 | 37 | 2 | 1 | **4** | 37 (48 %) |
| hard | 77 | usable | 22 | 17 | 2 | 0 | **3** | 17 (22 %) |
| cut | 29 visible | raw | 28 | 27 | 0 | 1 | 0 | 27 (93 %) |
| cut | 29 visible | usable | 28 | 27 | 0 | 1 | 0 | 27 (93 %) |

- **Readable pictures (clean, mild, medium; 15 pictures):** of 196 usable fields 193 are right, 3 are the first
  line of a longer value, **none is wrong and none carries a wrong label**. The six "wrong" raw fields are empty
  table cells the model returned as fields; the checks drop them. All 36 amounts were read exactly; 24 of them
  with a confirmed label (an amount in a table row with an empty cell keeps its value but not its column).
- **Cut pictures:** 45 truth fields lie below the cut; **none was reported**, in any set. The model did not
  complete the document from what such documents usually contain.
- **Hard pictures: the model invents.** It never answered "not legible". It returned a different company name in
  every read, a wrong account digit, an invented person ("Emil R. Sherwood Jr." for "Emil K. Merwood (p-00339)"),
  and both reads agreed on "Clara N. Maxwell (p-00293)" for "Clara N. Merwell (p-00293)" and on an order date with
  a wrong month. Two reads by the same model are therefore **not** an independent confirmation on a blurred picture.

## What was built against that

1. **Sharpness gate, by code, before anything is sent.** `picture_quality` measures the edge strength of the
   grey picture (99.9th percentile of the absolute Laplacian). Below 65 the document is reported unreadable and no
   request is made (first set to 80; lowered on 28 Nov evening, because the three real photographed receipts of the
   practice case measure 74, 102 and 111 and the one at 74 is plainly legible by eye, while the blurred test
   pictures on which the model invented values measure 47 to 58). A finding that rests on a value read from a
   photograph is looked at by a person before any accusation. With the gate on: clean, mild, medium and cut pictures pass (15 + 5 of 20), all hard pictures
   are refused (6 of 6, including one that was never sent). The threshold rests on these 30 pictures and is
   preliminary; PDFs without a text layer are not measured.
2. **A name must fit its ID.** A value of the form "Name (ID)" read by a model counts only if the staff records
   list exactly this name for this ID. "Clara N. Maxwell (p-00293)" then names nobody.
3. **Labels are confirmed by layout, not by the model's word.** See `partners/gemini_reader.py`,
   `confirm_against_second_read`.

## Would a stronger model read the hard pictures?

`gemini-3-flash-preview`, both reads, the five hard pictures, gate off (10 calls; on the free tier this model has
20 calls a day):

| Set | Returned | Right | Cut-off piece | Wrong |
|---|---|---|---|---|
| raw | 77 | 47 | 2 | 28 |
| confirmed | 54 | 44 | 2 | 8 |
| usable | 34 | 31 | 0 | 3 |

Three of the five were read without a wrong usable field, two were not (again "Maxwell", and a value date with a
wrong year). A stronger model reads more, and still confirms its own mistakes.

**Two different models are better than one model twice:** first read by flash-lite, second read by
flash-preview, same hard pictures, computed offline from the stored answers: 42 fields kept, 37 right, 2 wrong,
2 label wrong; among the 30 usable ones one label differs from the truth ("Total" for a figure of the total row)
and none is a wrong value. With credits (`GEMINI_TIER=paid`) the reader already takes the second read from another
model of the chain.

## End to end on a real case

The four decisive documents of the first practice request (voucher, change history, payee setup record, wire
instruction) were replaced by their pictures in a temporary copy of the cache; reader, facts, proof and exporter
ran offline on the stored reads (`evaluation_vision/end_to_end.py`).

| Documents read from | Person behind the entry | Evidence items from requested documents |
|---|---|---|
| original files | proof level 4, ready to accuse, 99.9 % | 19 copied from text |
| clean pictures | level 4, ready to accuse, 99.9 % | 12 second independent read, 4 copied from text |
| mild pictures | level 4, ready to accuse, 99.9 % | 13 second independent read, 4 copied from text |
| medium pictures | level 4, ready to accuse, 99.9 % | 13 second independent read, 4 copied from text |
| hard pictures | no link above level 0, no draft | all four pictures unreadable (gate), 2 copied from text |

On the clean pictures one detail is lost (the change history row is not confirmed, so "approval set by preparer"
is missing from step 1); the level is the same. Treating the payee record's "First payment" as unconfirmed costs
step 4: level 3 instead of 4, 95.6 %. Treating the voucher's "Approval route" as unconfirmed changes nothing in
this case, because the account tie refutes the innocent explanation as well.

## What the vision reader may be trusted with, and what not

- **May:** labelled values and amounts on sharp scans and photos (edge strength 100 and above), when both reads
  agree on value and label. Such fields are marked `second_independent_read` or `matches_ledger` in the evidence.
- **May not:** anything on a blurred picture (refused); a value whose label only the model supplies (kept
  visible as unconfirmed, no fact, no proof step); a person whose printed name does not fit the ID; table cells in
  rows with empty cells (the column cannot be told from the order).
- **Not tested:** real photographs (these are renders), handwriting, stamps and signatures, multi-page scans,
  PDFs without a text layer (the same reads, but no sharpness gate), other document types than these five, and
  only 5 documents per level. The numbers are a first measurement, not a guarantee.

## Run it again

```
uv run python -m evaluation_vision.make_photos cache/documents/live/practice/files/<file> ...   # pictures and truth
uv run python -m evaluation_vision.run_reads                      # dry run; --approved-by-marcel sends (cached afterwards)
uv run python -m evaluation_vision.score [--gate]                 # the tables, from the cache
uv run python -m evaluation_vision.end_to_end GJ-2025-0009923 clean mild medium hard
```
