# Related work and what to take from it

A literature check, weighted towards what [`METHODS.md`](METHODS.md) leaves out. Every reference was opened on
28 November 2026. † = publisher refused access; abstract read in the OpenAlex index. "Own reading" marks my
inference.

## Check of `METHODS.md`

All 25 references exist as cited; the closed-form numbers of sections 1 to 7 recompute correctly. To correct:

1. **Section 4, example.** 12,960 is 72 × 180: ledger ratios counted against a person, which section 0 excludes.
   Documents alone give 180; e-BH needs 583 for six accusations among 350.
2. **Section 2.** Wald's barrier (1−β)/α guarantees α/(1−β) by Ville's inequality: 1.25 % in the example, not
   1 %.
3. **Section 4.** Benjamini and Hochberg (1995) prove independence only; positive dependence is Benjamini and
   Yekutieli (2001).
4. **Section 5.** Frazier, Powell and Dayanik (2008) assume independent beliefs; siblings are their 2009 paper.
   "Expected posterior mean equals prior mean" fails in the engine, which skips some clearings.
5. **Section 8.** Risk-limiting audits take their probability from the auditor's random draw (Stark 2008: "a
   simple or stratified random sample"); Paper Trail ranks, so its bound rests on a model. Shekhar et al. (2023),
   the nearest relative, is missing.

## 1. Anytime-valid inference and audits

Guaranteed: if, for an innocent person, each factor has conditional expectation at most one given the past, the
product ever reaches 1/α with probability at most α, under any rule for the next document and any stopping time,
provided ratios are fixed before the outcome is seen. So gate on document facts only, ratios counted on innocent
look-alikes; then expected false accusations ≤ persons assessed with documents ÷ threshold (own derivation).

- Shekhar, Xu, Lipton, Liang, Ramdas (2023). "Risk-limiting financial audits via weighted sampling without
  replacement." arXiv:2305.06884. Confidence sequences for the misstated share under randomised weighted sampling,
  valid "regardless of the AI system accuracy".
- Derks, de Swart, Wagenmakers, Wetzels (2025). "The Bayesian approach to audit evidence: quantifying statistical
  evidence using the Bayes factor." doi:10.2308/ajpt-2021-086. Auditing's own case for likelihood ratios.
- In METHODS and verified: Ramdas, Grünwald, Vovk, Shafer (2023); Stark (2008).

## 2. Audit sampling as auditors practise it

ISA 530: audit sampling tests less than 100 % of items "such that all sampling units have a chance of
selection"; statistical sampling adds random selection and "measurement of sampling risk". Monetary unit sampling
is "value-weighted selection … in which sample size, selection and evaluation results in a conclusion in monetary
amounts", commonly with Stringer's bound. Picking suspicious items "does not constitute audit sampling" and
"cannot be projected to the entire population" (ISA 500).

- IAASA. ISA (Ireland) 530 "Audit sampling" (paragraph 5, Appendix 4), 500 "Audit evidence" (A65–A66).
  iaasa.ie/wp-content/uploads/2022/11/ISA-530_Oct_2022.pdf,
  iaasa.ie/wp-content/uploads/2023/10/ISA_500_UpdatedOct2023.pdf.
- Pap, van Zuijlen (1996). "On the asymptotic behaviour of the Stringer bound."
  doi:10.1111/j.1467-9574.1996.tb01503.x. No "rigorous mathematical proof" of the bound is known; asymptotically
  conservative for α ≤ 1/2.
- Sequential successor: Shekhar et al. (above).

## 3. Anomaly detection in ledgers, and language models

No study found tests a detector on confirmed fraud inside a ledger; all score entries, none names a person.

|Reference|Ground truth|Result|
|---|---|---|
|Diekmann, Jann (2010). "Benford's law and fraud detection: facts and legends." doi:10.1111/j.1468-0475.2010.00510.x|none|"very doubtful" that digit tests separate manipulated from genuine data|
|Schreyer, Sattarov, Borth, Dengel, Reimer (2017). "Detection of anomalies in large scale accounting data using deep autoencoder networks." arXiv:1709.05254|95 and 100 injected entries|F1 32.93 and 16.95|
|Sotiropoulos, Zhao, Liang, Akoglu (2023). "ADAMM: Anomaly detection of attributed multi-graphs with metadata: a unified neural network approach." arXiv:2311.07355|injected with expert guidance|beats separate detectors|
|Kadir, Macharla Vasu, Nair, Sonntag (2025). "AuditCopilot: Leveraging LLMs for fraud detection in double-entry bookkeeping." arXiv:2512.02726|a simulator; rule-made labels|beats rule tests; warns of hallucination and prompt injection|
|Liu, He, Ou, Zhu, Guo, Peng, Ananiadou (2026). "AuditFraudBench: Benchmarking audit judgment in detecting fraudulent misstatements." arXiv:2606.08345|real enforcement cases, in filings|language models "still struggle"|

## 4. Which item to inspect next

Closest formulation: active search. Each candidate is tested once, the reward is positives found within a fixed
budget, one answer informs similar candidates. No efficient policy is within a constant factor of the optimum;
policies that weigh an answer by what it changes within the remaining budget beat greedy ones.

- Jiang, Malkomes, Converse, Shofner, Moseley, Garnett (2017). "Efficient nonmyopic active search."
  proceedings.mlr.press/v70/jiang17d.html. Hardness; a policy "always considering the entire remaining search
  budget".
- Jiang, Garnett, Moseley (2019). "Cost effective active search."
  papers.nips.cc/paper/8734-cost-effective-active-search. Our criterion: a given number of positives at least cost.
- Frazier, Powell, Dayanik (2009). "The knowledge-gradient policy for correlated normal beliefs."
  doi:10.1287/ijoc.1080.0314. One measurement updates related alternatives.

## 5. Entity resolution and link analysis

Standard: compare fields pairwise, weigh each agreement by its likelihood ratio between matches and strangers,
decide link, possible link (human review) or non-link. Pitfalls: agreements are not independent; a common value
shows little, a rare one much; links are not transitive.

- Fellegi, Sunter (1969)†. "A theory for record linkage." doi:10.1080/01621459.1969.10501049. The optimal
  three-decision rule.
- Binette, Steorts (2022). "(Almost) all of entity resolution." arXiv:2008.04443. Review; the pitfalls (text read).
- Van Vlasselaer, Eliassi-Rad, Akoglu, Snoeck, Baesens (2017). "GOTCHA! Network-based fraud detection for social
  security fraud." doi:10.1287/mnsc.2016.2489. Links through shared resources found "up to 55% additional
  fraudsters".

## 6. Multiple testing with dependence

Safe under any dependence: e-BH (Wang and Ramdas 2022, in METHODS and verified); Benjamini-Hochberg with the
factor Σ1/i; averaging e-values. Unsafe: one ratio per overlapping rule, multiplied and read as a probability.

- Benjamini, Yekutieli (2001). "The control of the false discovery rate in multiple testing under dependency."
  doi:10.1214/aos/1013699998. Valid under positive regression dependence; otherwise "a simple conservative
  modification".
- Niculescu-Mizil, Caruana (2005). "Predicting good probabilities with supervised learning."
  doi:10.1145/1102351.1102430 (authors' copy read). Naive Bayes, with its "unrealistic independence assumptions",
  pushes "probabilities toward 0 and 1".

## 7. Materiality

ISA 320 sets materiality for the financial statements as a whole and, below it, performance materiality as a
margin for undetected misstatements. Its only numbers are examples: 5 % of profit before tax for a manufacturer,
1 % of revenue or expenses for a not-for-profit entity. Eight UK firms' ranges for public interest entities, per
their regulator: profit before tax 3–10 %, revenue 0.25–5 %, net assets up to 5 %; performance materiality
40–90 % of overall; clearly trivial up to 5 %. ISA 450: misstatements are accumulated unless "clearly trivial";
one below materiality can be material by its circumstances, and fraud is considered "even if the size of the
misstatement is not material".

- IAASA. ISA (Ireland) 320 (paragraphs 9–11, A4, A7), 450 (5, A2, A16–A17), 240 (37, A53).
  iaasa.ie/wp-content/uploads/2022/09/ISA320I.pdf, iaasa.ie/wp-content/uploads/2022/09/ISA450I.pdf,
  iaasa.ie/wp-content/uploads/2022/11/ISA-240_Oct_2022.pdf.
- FRC (2017). "Audit quality thematic review: materiality." frc.org.uk/docs/3355/html/.
- IDW PS 250 n.F. (2012): text not opened (members only); a trade notice confirms title and date
  (betriebs-berater.ruw.de/bilanzrecht/nachrichten/IDW-PS-250-n.F.-zur-Wesentlichkeit-im-Rahmen-der-Abschlusspruefung-8632).
  Per the audit chamber (wpk.de/neu/anwendung-der-international-standards-on-auditing-isa-in-deutschland/), the
  ISA [DE] replaced the corresponding IDW standards for periods from 15 December 2021: ISA [DE] 320 and 450, by
  my inference.

## 8. What audit firms describe as their own tooling

ISA 240 (33(a)) requires testing journal entries; A44 lists the criteria: unusual or seldom-used accounts,
people who typically make no entries, period-end entries with little explanation, missing account numbers, round
or consistent ending numbers. Firms and vendors advertise whole-ledger analytics: EY's Helix for
"full-population analysis" (ey.com/en_gl/services/audit/technology); KPMG: "You can audit 100% of data with AI"
(kpmg.com/xx/en/what-we-do/services/audit/ai-and-technology.html); the vendor MindBridge to "analyze 100% of
journal entries" (mindbridge.ai/blog/new-year-new-je-testing-enhance-your-journal-entry-testing-with-mindbridge).
A field study found process mining feasible within the standards (Werner, Wiese, Maas 2021, "Embedding process
mining into financial statement audits", doi:10.1016/j.accinf.2021.100514). The two firm pages mention neither
fraud nor sampling nor document requests: ranking requests under a budget and a proof gate per person are ours
(own reading).

## What Paper Trail should take from this before tomorrow

Ranked by expected benefit for (a) right people, (b) fewer units, (c) a defensible guarantee. None costs a
request or replaces the proof table.

1. **Decide accusations at proof level 3 from counts, not from 0.9** (a, b, c). Three culprits stand at level 3
   with suspicion 0.6, unaccused; at 0.5 six are found instead of three, none falsely (`evaluation/RESULTS.md`).
   METHODS section 7 counts 6 of 6 links at level 3 or above real and 0 of 195 innocent links there: precision at
   least 61 % (95 %), so accusing pays if a false accusation costs under 1.5 correct ones. The counts give
   `document_refutes_innocent_explanation` a ratio of 16 to 40, replacing the typed 6 and 30.
2. **Publish the error rate with denominators** (c): at most 1.5 % of innocent links reach level 3 (95 %); a
   precision floor of 90 % needs 29 clean accusations, hence the 20 seeds.
3. **Choose the entry, not only the case** (b). Given the right entries, the reader proves the same three
   culprits in 29 requests, not 101: count per kind of case and entry role how often an answer carried a
   person-identifying document; rank by it.
4. **Let exploration depend on units left** (b): replace `optimism_bonus` (`engine/priority.py`) by the family
   knowledge gradient of `engine/inference.py`, capped at the remaining budget.
5. **Say what the numbers are** (c): the residual risk in `priority.stop_summary` is a model estimate; `mus` in
   `evaluation/benchmark.py` is a weighted random order by amount, not monetary unit sampling.
6. **Link analysis on free records** (a): where supplier, payee and staff records carry account, address or
   phone, join on normalised values, drop values that many records share (own reading), emit candidates; split
   the ratio 30 of `document_links_counterparty_to_person` by kind.
7. **Two statistical repairs** (b). Rules 20, 22 and 50: count payment runs, not invoices; Benjamini-Hochberg
   across suppliers instead of fixed tails. `priority.observe`: count a clearing "for a reason of its own" at
   part weight, or the family mean only rises (own reading).
8. **Show severity against materiality** (c): each case's recomputed amount beside overall and performance
   materiality from the planning document, cases added up; never drop a named person's case for its size.

## Tempting but not for tomorrow

- Autoencoders, graph neural networks: training per ledger; validated on injected anomalies only.
- A language model as judge: scored against rule-made labels; against hard rule 4.
- e-BH as accusation gate: among 350 candidates it asks 583 to 3,500 to one; counted ratios reach 40.
- Confidence sequences for the remainder: 20 clean random draws bound the hit rate only below 14 %.

## Not verified

Not opened, so not cited: PCAOB AS 2315 and the CPA Canada guide on journal entry testing (HTTP 403), AICPA
AU-C 530, the IAASB's own ISA files (read in the Irish regulator's copy), Stringer 1963, the PwC and Deloitte
technology pages, any firm's sampling tool. Record only, among the METHODS references: Good 1950 and 1979, Wald
1945, Thompson 1933, Howard 1966, Brier 1950, Ayer et al. 1955, Zadrozny and Elkan 2002, Lindeman and Stark 2012,
Raiffa and Schlaifer 1961; formulas recomputed, other statements unchecked.
