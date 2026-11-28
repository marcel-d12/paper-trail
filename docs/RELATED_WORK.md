# Related work and what to take from it

A literature check for six questions, weighted towards what [`METHODS.md`](METHODS.md) leaves out. Every reference
was opened on 28 November 2026 (arXiv or DOI registry record with abstract, publisher page, or text). † = publisher
refused automated access; abstract read in the OpenAlex index. "Own reading" marks my inference.

## Check of `METHODS.md`

All 25 references exist as cited (DOI registry; Ville 1939 at Numdam; both books in a library catalogue); the
closed-form numbers of sections 1 to 7 recompute correctly. To correct:

1. **Section 4, example.** 12,960 is 72 × 180: ledger ratios counted against a person, which section 0 excludes.
   Documents alone give 180; e-BH needs 583 for six accusations among 350.
2. **Section 2.** Wald's barrier (1−β)/α guarantees α/(1−β) by Ville's inequality: 1.25 % in the example, not
   1 %.
3. **Section 4.** Benjamini and Hochberg (1995) prove independence only; positive dependence is Benjamini and
   Yekutieli (2001).
4. **Section 5.** Frazier, Powell and Dayanik (2008) assume independent beliefs; siblings are their 2009 paper.
   "Expected posterior mean equals prior mean" fails in the engine, which counts confirmations but not every
   clearing.
5. **Section 8.** A risk-limiting audit's probability comes from the auditor's random draw (Stark 2008: "a simple
   or stratified random sample"); Paper Trail ranks, so its bound rests on a model of innocent people's documents.
   Shekhar et al. (2023), the nearest relative in financial auditing, is missing.
6. **Section 1.** The smallest perceptible weight is in Good (1985), "Weight of evidence: a brief survey", in
   *Bayesian Statistics 2* (text opened), which is not listed.

## 1. Anytime-valid inference and audits

Guaranteed: if, for an innocent person, each factor has conditional expectation at most one given the past, the
product ever reaches 1/α with probability at most α, under any rule for the next document and any stopping time.
Condition: ratios are fixed before the outcome is seen. Election and financial audits take the null distribution
from their own random sampling; a ranked queue cannot. Simplest correct use: gate on document facts only, ratios
counted on innocent look-alikes; then expected false accusations ≤ persons assessed with documents ÷ threshold
(own derivation: Ville from each person's first document, summed).

- Shekhar, Xu, Lipton, Liang, Ramdas (2023). "Risk-limiting financial audits via weighted sampling without
  replacement." arXiv:2305.06884. Confidence sequences for the misstated share under randomised weighted sampling,
  valid "regardless of the AI system accuracy".
- Stark (2023). "ALPHA: Audit that learns from previously hand-audited ballots." arXiv:2201.02707. Risk limit: the
  largest chance of not correcting a wrong outcome; generalises the Wald-based BRAVO.
- Derks, de Swart, Wagenmakers, Wetzels (2025). "The Bayesian approach to audit evidence: quantifying statistical
  evidence using the Bayes factor." doi:10.2308/ajpt-2021-086. Auditing's own case for likelihood ratios.

## 2. Audit sampling as auditors practise it

ISA 530: audit sampling tests less than 100 % of items "such that all sampling units have a chance of selection",
to conclude about the population; statistical sampling adds random selection and "measurement of sampling risk";
misstatements found are projected. Monetary unit sampling is "value-weighted selection … in which sample size,
selection and evaluation results in a conclusion in monetary amounts": typically every n-th currency unit, so
items above the interval are certain, with Stringer's bound on the misstatement. Picking suspicious items "does
not constitute audit sampling" and "cannot be projected to the entire population" (ISA 500).

- IAASA (2022, 2023). ISA (Ireland) 530 "Audit sampling" (paragraphs 5, 7, 14, Appendix 4), 500 "Audit evidence"
  (A65–A66). iaasa.ie.
- Pap, van Zuijlen (1996). "On the asymptotic behaviour of the Stringer bound."
  doi:10.1111/j.1467-9574.1996.tb01503.x. No "rigorous mathematical proof" of the bound is known; asymptotically
  conservative for α ≤ 1/2.
- Berger, Chiodini, Zenga (2021). "Bounds for monetary-unit sampling in auditing: an adjusted empirical likelihood
  approach." doi:10.1007/s00362-020-01209-w. A successor, tighter in simulation; Shekhar et al. is the sequential
  one.

## 3. Anomaly detection in ledgers, and language models

No study found tests a detector on confirmed fraud inside a ledger; all score entries, none names a person.

| Reference | Ground truth | Result |
|---|---|---|
| Diekmann, Jann (2010). "Benford's law and fraud detection: facts and legends." doi:10.1111/j.1468-0475.2010.00510.x | none | "very doubtful" that digit tests separate manipulated from genuine data |
| Schreyer, Sattarov, Borth, Dengel, Reimer (2017). "Detection of anomalies in large scale accounting data using deep autoencoder networks." arXiv:1709.05254 | 95 and 100 injected synthetic entries | F1 32.93 and 16.95 |
| Sotiropoulos, Zhao, Liang, Akoglu (2023). "ADAMM: Anomaly detection of attributed multi-graphs with metadata: a unified neural network approach." arXiv:2311.07355 | injected with expert guidance | entries as graphs; beats separate graph and tabular detectors |
| Kadir, Macharla Vasu, Nair, Sonntag (2025). "AuditCopilot: Leveraging LLMs for fraud detection in double-entry bookkeeping." arXiv:2512.02726 | a simulator; labels made by rule tests | beats rule tests; warns of hallucination and prompt injection |
| Liu, He, Ou, Zhu, Guo, Peng, Ananiadou (2026). "AuditFraudBench: Benchmarking audit judgment in detecting fraudulent misstatements." arXiv:2606.08345 | real enforcement cases, in filings | language models "still struggle" |

## 4. Which item to inspect next

Closest formulation: active search. Each candidate is tested once, the reward is positives found within a fixed
budget, one answer informs similar candidates. Known: no efficient policy is within a constant factor of the
optimum; lookahead can beat greedy "by any arbitrary degree"; good policies weigh an answer by what it changes
within the remaining budget.

- Garnett, Krishnamurthy, Xiong, Schneider, Mann (2012). "Bayesian optimal active search and surveying."
  arXiv:1206.6406. The optimal policy and the lookahead result.
- Jiang, Malkomes, Converse, Shofner, Moseley, Garnett (2017). "Efficient nonmyopic active search."
  proceedings.mlr.press/v70/jiang17d.html. Hardness; a policy "always considering the entire remaining search
  budget".
- Jiang, Garnett, Moseley (2019). "Cost effective active search."
  papers.nips.cc/paper/8734-cost-effective-active-search. Our criterion: a given number of positives at least cost;
  beats greedy.
- Frazier, Powell, Dayanik (2009). "The knowledge-gradient policy for correlated normal beliefs."
  doi:10.1287/ijoc.1080.0314. One measurement updates related alternatives.

## 5. Entity resolution and link analysis

Standard: compare fields pairwise, weigh each agreement by its likelihood ratio between matches and strangers,
decide link, possible link (human review) or non-link; block first, cluster after. Pitfalls in the review:
agreements are not independent (address with phone); a common value shows little, a rare one much; links are not
transitive. Own reading: a value shared by many records (a hub) deserves no weight.

- Fellegi, Sunter (1969)†. "A theory for record linkage." doi:10.1080/01621459.1969.10501049. The optimal
  three-decision rule.
- Binette, Steorts (2022). "(Almost) all of entity resolution." arXiv:2008.04443. Review; source of the pitfalls
  (text read).
- Van Vlasselaer, Eliassi-Rad, Akoglu, Snoeck, Baesens (2017). "GOTCHA! Network-based fraud detection for social
  security fraud." doi:10.1287/mnsc.2016.2489. Links through shared resources found "up to 55% additional
  fraudsters".

## 6. Multiple testing with dependence

Safe under any dependence: e-BH, also with adaptively chosen samples; Benjamini-Hochberg with the factor Σ1/i;
averaging e-values (multiplying only independent or sequential ones). Unsafe: one ratio per overlapping rule,
multiplied and read as a probability.

- Benjamini, Yekutieli (2001). "The control of the false discovery rate in multiple testing under dependency."
  doi:10.1214/aos/1013699998. Valid under positive regression dependence; otherwise "a simple conservative
  modification".
- Xu, Wang, Ramdas (2021). "A unified framework for bandit multiple testing." arXiv:2107.07322. False discovery
  control "for arbitrary composite nulls, exploration rules and stopping times".
- Niculescu-Mizil, Caruana (2005). "Predicting good probabilities with supervised learning."
  doi:10.1145/1102351.1102430 (authors' copy read). Naive Bayes, with its "unrealistic independence assumptions",
  pushes "probabilities toward 0 and 1".

## What Paper Trail should take from this before tomorrow

Ranked by expected benefit: (a) right people, (b) fewer units, (c) defensible guarantee. None costs a request or
replaces the proof table.

1. **Decide accusations at proof level 3 from counts, not from 0.9** (a, b, c). Three culprits stand at level 3
   with suspicion 0.6, unaccused; at 0.5 six are found instead of three, none falsely (`evaluation/RESULTS.md`).
   Counted (METHODS section 7): 6 of 6 links at level 3 or above real, 0 of 195 innocent links there, so
   precision is at least 61 % (95 %). At that floor accusing pays if a false accusation costs under 1.5 correct
   ones; 29 clean links raise it to 90 %. The same counts give `document_refutes_innocent_explanation` a ratio of
   16 to 40, replacing the typed 6 and 30.
2. **Publish the error rate with denominators** (c): at most 1.5 % of innocent links reach level 3, or 39 % of
   companies if companies are the unit; "below 5 % false" needs 59 clean accusations, hence the 20 seeds.
3. **Choose the entry, not only the case** (b). Handed the right entries, the reader proves the same three
   culprits in 29 requests instead of 101. Count per kind of case and entry role how often an answer carried a
   person-identifying document; rank entries by it.
4. **Let exploration depend on units left** (b): replace `optimism_bonus` (`engine/priority.py`) by the family
   knowledge gradient of `engine/inference.py`, capped at the remaining budget.
5. **Call the residual risk a model estimate** (c) in `priority.stop_summary`: ranking selects specific items;
   20 clean random draws would bound the hit rate only below 14 %.
6. **Name the baseline** (c): `mus` in `evaluation/benchmark.py` is a weighted random order by amount, without
   interval, certain items or bound; monetary unit sampling concludes in money, not persons.
7. **Link analysis on free records** (a): where supplier, payee and staff records carry account, address or
   phone, join on normalised values, drop hubs, emit candidates; split the ratio 30 of
   `document_links_counterparty_to_person` by kind.
8. **Two statistical repairs** (b). Rules 20, 22 and 50: count payment runs, not invoices, and use
   Benjamini-Hochberg across suppliers instead of fixed tails. `priority.observe`: count a clearing "for a reason
   of its own" at part weight, or the family mean only rises (own reading).

## Tempting but not for tomorrow

- Autoencoders and graph neural networks: training per ledger; validated on injected anomalies only; name no
  person.
- A language model judging entries: scored against rule-made labels, prompt-sensitive, against hard rule 4.
- Confidence sequences for the unrequested remainder: need random draws, hence counted units.
- e-BH as accusation gate: among 350 candidates it asks 583 to 3,500 to one; counted ratios are 16 to 40.
- Full nonmyopic search and collective entity resolution: computation and tuning.
- Local false discovery rates (Efron 2004†: for "hundreds or thousands of cases") and Benford tests: too few
  comparable tests; they flag entries, not people.

## Not verified

Not opened, so not cited: PCAOB AS 2315 (HTTP 403), AICPA AU-C 530, the IAASB's own ISA files (the Irish
regulator's reproduction was read), Stringer 1963. Record only, among the METHODS references: Good 1950 and 1979,
Wald 1945, Thompson 1933, Howard 1966, Brier 1950, Ayer et al. 1955, Zadrozny and Elkan 2002, Lindeman and Stark
2012, Raiffa and Schlaifer 1961; their formulas were recomputed, other statements not checked.
