# Methods: the mathematics behind Paper Trail

Written for a reader with a physics background and no auditing experience. Every formula here is
implemented as a pure function in [`engine/inference.py`](../engine/inference.py) and tested in
[`tests/test_inference.py`](../tests/test_inference.py); the numeric examples are the outputs of
those functions. The last section says plainly which parts the tool already uses and which numbers
are still set by hand.

## 0. The problem as a measurement problem

A company's ledger has about a million lines. A few people have falsified some of them. The
auditor can look at the whole ledger for free, but the paperwork behind a single entry (order,
invoice, approval record, bank details) must be requested, and each request costs one unit.
Wrongly accusing someone counts against the auditor.

In the language of an experiment:

- For each person $i$ and case $c$ there is a hypothesis $H_{ic}$: "person $i$ is responsible for
  case $c$", with the null hypothesis $\bar H_{ic}$: "is not".
- The free ledger gives weak, cheap evidence about which cases are odd (an anomaly, not yet a culprit).
- A requested document is a measurement with a cost. We choose which measurement to take next,
  and when to stop.
- At the end there are three possible actions per person: accuse, set aside, or leave open.

Three questions follow, and the sections answer them in turn: how to add up evidence (1 to 3),
how to decide for many candidates at once without fooling ourselves (2 and 4), and which
measurement to take next (5 and 6). Section 7 asks whether the stated probabilities deserve
their name.

One distinction runs through everything and is the mathematical form of "suspicion is not proof":

| | Null hypothesis | Evidence comes from | What it may be used for |
|---|---|---|---|
| Anomaly | "this supplier, employee or customer behaves like the others" | statistical rules on the free ledger | deciding which case deserves a request |
| Responsibility | "this person is not responsible" | facts read from requested documents | deciding whom to accuse |

A supplier who is paid unusually fast is a real anomaly whether or not anyone did wrong: the
organisers plant innocent look-alikes on purpose. A small p-value of a ledger rule therefore says
nothing reliable about a person, and the guarantees of sections 2 and 4 for accusations can only
rest on document evidence.

## 1. Weight of evidence

**Problem.** Several facts speak for or against a hypothesis. How do they combine, and in which
unit can a human follow the sum?

**Formula.** Bayes' theorem in odds form: with prior odds $O(H)$ and facts $E_1,\dots,E_n$ that
are independent given $H$ and given $\bar H$,

$$
O(H \mid E_1,\dots,E_n) \;=\; O(H)\,\prod_{k=1}^{n} \Lambda_k ,
\qquad
\Lambda_k = \frac{P(E_k \mid H)}{P(E_k \mid \bar H)} .
$$

Taking logarithms turns the product into a sum. The weight of one fact, in decibans (Turing's
unit, popularised by Good), is

$$
W_k = 10 \log_{10} \Lambda_k ,
\qquad
W_{\text{total}} = 10\log_{10} O(H) + \sum_k W_k ,
\qquad
P(H \mid E) = \frac{1}{1 + 10^{-W_{\text{total}}/10}} .
$$

One bit is a ratio of 2, which is 3.01 decibans; 10 decibans are a factor of ten in the odds. Good
reports that one deciban is about the smallest change in weight of evidence a person can perceive,
which makes the unit useful on a screen.

**Dependent facts.** Two ledger rules that fire on the same entries are not two observations.
For signals declared to belong to one group $g$, the library counts the strongest weight in full
and shrinks the others:

$$
W_g = W_{(1)} + \rho \sum_{j \ge 2} W_{(j)}, \qquad |W_{(1)}| \ge |W_{(2)}| \ge \dots, \quad \rho \in [0,1].
$$

$\rho = 1$ is the naive product, $\rho = 0$ says the group is one observation seen several times.

**Assumed.** That the likelihood ratios are right and that facts in different groups are
conditionally independent. **Guaranteed.** Only the arithmetic: the shrink rule interpolates
between two exact end points and is not a bound. **Not guaranteed.** Anything about a hand-set ratio.

**Example.** The first case of the practice company that the practice API confirmed. Prior odds
0.05; ledger rules with ratios 8, 3, 1.5 and 2; document facts with ratios 6 and 30 (all six set by hand).

| | ratio | weight |
|---|---|---|
| prior odds | 0.05 | −13.0 db |
| four ledger signals | 72 | +18.6 db |
| two document facts | 180 | +22.6 db |
| posterior odds | 648 | +28.1 db, i.e. 99.85 % |

If the four ledger signals are treated as one group and the two document facts as another, the
total becomes 10.8 db (92.3 %) at $\rho = 0$ and 19.5 db (98.9 %) at $\rho = 0.5$.

**References.** I. J. Good, *Probability and the Weighing of Evidence*, 1950. I. J. Good, "Studies
in the history of probability and statistics XXXVII: A. M. Turing's statistical work in World War
II", *Biometrika*, 1979.

## 2. Deciding sequentially, with a guarantee that survives adaptive choices

**Problem.** Documents arrive one at a time. After each we may stop and accuse, stop and set the
person aside, or ask for another. We choose the next document in the light of the previous ones.
Fixed-sample statistics do not allow this: looking at the data and then deciding whether to
continue inflates the error rate without limit.

**Wald's sequential probability ratio test.** Let $L_n = \sum_{k \le n} \ln \Lambda_k$ be the
running log likelihood ratio. For tolerated error rates $\alpha$ (accusing an innocent person)
and $\beta$ (setting a guilty one aside):

$$
\text{accuse when } L_n \ge A = \ln\frac{1-\beta}{\alpha},
\qquad
\text{set aside when } L_n \le B = \ln\frac{\beta}{1-\alpha},
\qquad
\text{otherwise ask again.}
$$

The picture is a random walk between two absorbing barriers. If the person is guilty the walk
drifts upward by $D_1 = \mathbb{E}_1[\ln\Lambda]$ per document, the Kullback-Leibler divergence
of "guilty" from "innocent"; if innocent it drifts downward by $D_0 = \mathbb{E}_0[-\ln\Lambda]$.
Distance over drift gives Wald's approximation for the expected number of documents,

$$
\mathbb{E}_1[N] \approx \frac{d(1-\beta \,\Vert\, \alpha)}{D_1},
\qquad
\mathbb{E}_0[N] \approx \frac{d(\alpha \,\Vert\, 1-\beta)}{D_0},
\qquad
d(x \Vert y) = x\ln\frac{x}{y} + (1-x)\ln\frac{1-x}{1-y},
$$

and for independent documents no sequential test with these error rates needs fewer on average
(Wald and Wolfowitz).

**Ville's inequality: the modern reading.** Under the null hypothesis the likelihood ratio
$M_n = \prod_{k\le n}\Lambda_k$ is a nonnegative martingale with $M_0 = 1$: whatever we have seen
and whichever document we pick next, the conditional expectation of the next factor is
$\int (p_1/p_0)\,p_0 = 1$. For such a process

$$
P_0\!\left(\exists\, n:\; M_n \ge \tfrac{1}{\alpha}\right) \;\le\; \alpha .
$$

In words: if the person is innocent, the probability that the evidence **ever** reaches
$1/\alpha$ is at most $\alpha$, for any rule of choosing documents and any stopping time,
including "stop as soon as it looks good". This is the foundation of *e-processes*, *test
martingales* and *anytime-valid inference*. It needs no independence between documents, only that
each factor is an honest likelihood ratio given the past: $\mathbb{E}_0[\Lambda_k \mid \text{past}] \le 1$.

**Assumed.** Honest (or conservative) likelihood ratios. **Guaranteed.** The bound above, exactly.
**Not guaranteed.** Power: how soon a guilty person is found depends on how informative the
documents are. A ratio that is too generous to the accusation voids the bound, which is why
section 3 derives conservative ratios from counts.

**What each barrier guarantees.** Wald's $\alpha$ is an approximation that ignores the overshoot.
By Ville's inequality the barrier $A = \ln\frac{1-\beta}{\alpha}$ guarantees a false-accusation rate
of at most $\alpha/(1-\beta)$, not $\alpha$; the barrier $\ln(1/\alpha)$ guarantees $\alpha$ exactly.

**Example.** $\alpha = 0.01$, $\beta = 0.2$: $A = \ln 80 = 4.38$ (19.0 db), $B = -1.60$ (−6.9 db);
the guaranteed false-accusation rate at this barrier is $0.01/0.8 = 1.25\,\%$.
If our two kinds of document fact really carried ratios 6 and 30, the mean information would be
2.60 nats (3.75 bits) per document, and reaching $1/\alpha = 100$ would take about
$\ln 100 / 2.60 = 1.8$ documents: roughly two units per accusation is the floor at this error rate.
In the seeded simulation of the test suite (an innocent person, the next document chosen
according to the evidence so far, stop at the first crossing) 4.1 % of 4,000 runs ever reached
$1/\alpha$ for $\alpha = 0.05$. Wald's formula predicted 27.3 and 24.2 documents for a weakly
informative document type; the simulation needed 29.4 and 25.6 (the surplus is the overshoot over
the barrier), with 4.2 % false accusations and 8.5 % misses against tolerated 5 % and 10 %.

**References.** A. Wald, "Sequential tests of statistical hypotheses", *Annals of Mathematical
Statistics*, 1945. A. Wald and J. Wolfowitz, "Optimum character of the sequential probability
ratio test", *Annals of Mathematical Statistics*, 1948. J. Ville, *Étude critique de la notion de
collectif*, 1939. G. Shafer, "Testing by betting: a strategy for statistical and scientific
communication", *Journal of the Royal Statistical Society A*, 2021. A. Ramdas, P. Grünwald,
V. Vovk and G. Shafer, "Game-theoretic statistics and safe anytime-valid inference", *Statistical
Science*, 2023.

## 3. From a rule's p-value, and from counted cases, to evidence

**Problem.** The ledger rules compute tail probabilities, for example "9 of this supplier's 27
invoices were paid early, against a company-wide rate of 3 %": $p = P(X \ge 9) = 5.6\times10^{-8}$
for $X \sim \mathrm{Bin}(27, 0.03)$. The engine then multiplies by a ratio somebody typed in. What
is the honest strength of such a p-value?

**E-values.** An e-value is a nonnegative statistic $E$ with $\mathbb{E}_0[E] \le 1$. By Markov's
inequality $P_0(E \ge 1/\alpha) \le \alpha$, products of sequentially valid e-values are again
e-values (this is section 2), and the arithmetic mean of e-values is an e-value under **any**
dependence. A likelihood ratio is the prototype.

**Calibrators.** A decreasing function $f$ on $[0,1]$ with $\int_0^1 f = 1$ turns any valid
p-value into an e-value. Two are implemented:

$$
f_\kappa(p) = \kappa\, p^{\kappa-1} \quad (0<\kappa<1, \text{ chosen in advance}),
\qquad
f(p) = \int_0^1 \kappa\,p^{\kappa-1}\,d\kappa = \frac{1 - p + p\ln p}{p\,(\ln p)^2}.
$$

**The Sellke-Bayarri-Berger bound.** The supremum of $f_\kappa(p)$ over $\kappa$ is

$$
\sup_\kappa \kappa p^{\kappa-1} = \frac{1}{-e\,p \ln p} \qquad (p < 1/e),
$$

the largest Bayes factor against the null that a p-value can support under a wide class of
alternatives. It is a ceiling, not an e-value, because it picks $\kappa$ after seeing $p$.

| p | $f_{1/2}(p)$ | integrated $f(p)$ | ceiling |
|---|---|---|---|
| 0.05 | 2.2 | 1.8 | 2.5 |
| 0.01 | 5.0 | 4.5 | 8.0 |
| $10^{-3}$ | 15.8 | 20.8 | 53.3 |
| $10^{-6}$ | 500 | 5,239 | 26,628 |

The famous p = 0.05 is worth at most 2.5 to 1. For the supplier above ($p = 5.6\times10^{-8}$) the
three numbers are 2,105, about 63,600 and about 390,600: far more than the hand-set ratio of 6,
but as evidence for "this supplier is paid unlike the others", not for anyone's guilt (section 0).

**Conservative likelihood ratios from counted cases.** For a document fact $F$ ("the payee's
account is an employee's payroll account") the ratio $P(F\mid H)/P(F\mid\bar H)$ can be estimated
from cases whose truth is known: $F$ seen in $k_1$ of $n_1$ real cases and in $k_0$ of $n_0$
innocent ones. With exact (Clopper-Pearson) confidence bounds $\underline{p}$, $\overline{p}$ at
level $1-\delta$ each,

$$
\underline{\Lambda} = \frac{\underline{p}(k_1, n_1)}{\overline{p}(k_0, n_0)} \;\le\; \Lambda
\quad\text{with probability at least } 1 - 2\delta .
$$

If $F$ was never seen among $n_0$ innocent cases, $\overline{p} \approx 3/n_0$ (the "rule of
three"): 40 innocent cases without the fact justify a ratio of about 8 when the fact shows in 9 of
10 real cases, and a ratio of 30 needs on the order of a hundred innocent cases. This is what it
costs to replace a typed-in number by a measured one.

**Assumed.** Valid p-values (the binomial tails are exact and, being discrete, conservative), and
for the counted ratios that the labelled cases are a fair sample of what the tool will meet.
**Guaranteed.** $\mathbb{E}_0[f(P)] \le 1$; checked in the tests by exact enumeration over the
binomial distribution, without simulation. **Not guaranteed.** That an anomaly is a fraud.

**References.** G. Shafer, A. Shen, N. Vereshchagin and V. Vovk, "Test martingales, Bayes factors
and p-values", *Statistical Science*, 2011. V. Vovk and R. Wang, "E-values: calibration,
combination and applications", *Annals of Statistics*, 2021. T. Sellke, M. J. Bayarri and
J. O. Berger, "Calibration of p values for testing precise null hypotheses", *The American
Statistician*, 2001.

## 4. Many candidates at once

**Problem.** A company has hundreds of employees and suppliers. Test each at level $\alpha$ and
some will look guilty by chance. The quantity to control is the false discovery rate: the expected
share of wrong ones among those we name.

**Benjamini-Hochberg.** Sort the p-values, $p_{(1)} \le \dots \le p_{(m)}$, take the largest $k$
with $p_{(k)} \le \alpha k/m$ and name those $k$. For independent (or positively dependent) tests
the false discovery rate is at most $\alpha\, m_0/m$, with $m_0$ the number of true nulls.

**e-BH.** With e-values instead, sorted decreasingly, $e_{(1)} \ge \dots \ge e_{(m)}$:

$$
k^\ast = \max\left\{ k : e_{(k)} \ge \frac{m}{\alpha\,k} \right\},
\qquad \text{name the } k^\ast \text{ candidates with the largest e-values.}
$$

The false discovery rate is at most $\alpha\,m_0/m$ under **arbitrary dependence** between the
e-values. That matters here: evidence about colleagues who approve each other's entries is anything
but independent. $m$ counts every candidate under consideration, including those without any evidence.

**Local false discovery rate.** For screening, a per-item probability is more useful than a
yes/no list. In Efron's two-groups model a z-score is null with probability $\pi_0$, with density
$\varphi$ (the "theoretical null", standard normal), and non-null otherwise; with mixture density $f$,

$$
\mathrm{fdr}(z) = \frac{\pi_0\,\varphi(z)}{f(z)} = P(\text{null} \mid z),
\qquad
\hat\pi_0 = \frac{\#\{p_i > \lambda\}}{m\,(1-\lambda)} \;\; (\lambda = \tfrac12,\ \text{Storey}),
$$

and $1 - \mathrm{fdr}(z)$ estimates "this flagged item is a real anomaly". $f$ is estimated by a
Gaussian kernel density. The library also returns q-values, the tail-area version
$\min_{t \ge p_i} \hat\pi_0\, m\, t / \#\{p_j \le t\}$, which is steadier when only a few hundred
tests exist.

**Assumed.** BH: independence (Benjamini and Hochberg 1995) or positive regression dependence
(Benjamini and Yekutieli 2001). e-BH: valid e-values, nothing else. Local
fdr: null z-scores are standard normal, most items are null, and hardly any true anomaly sits
near zero; with a few hundred tests the far tail of $\hat f$ is rough. **Guaranteed.** The stated
bounds for BH and e-BH. **Not guaranteed.** The local fdr is an estimate, not a bound.

**Example.** $m = 350$ employees and $\alpha = 0.1$: a single accusation needs evidence of
$350/0.1 = 3{,}500$ to 1; six accusations together need 583 each. The confirmed practice case has a
ratio of $6 \times 30 = 180$ (22.6 db) from its two document facts and would not pass this gate; the
12,960 an earlier version quoted multiplied in the ledger signals (72), which section 0 excludes from
the evidence against a person. Among 350 candidates e-BH asks more than counted ratios can give, so
it is not the accusation gate (see [`RELATED_WORK.md`](RELATED_WORK.md)). In the
test suite, 40 innocent candidates whose e-values move in perfect lockstep plus 10 guilty ones
gave a false discovery rate of 0.2 % for e-BH (bound 8 %) at a power of 76 %; BH on independent
p-values sat at 7.95 % (bound 8 %) with full power: e-BH pays for its robustness with caution. A
planted group (900 nulls, 100 items at $z \sim N(4,1)$) gave $\hat\pi_0 = 0.89$ and a local fdr of
0.92 at $z = 2$, 0.43 at 2.5, 0.14 at 3 and 0.03 at 3.5.

**References.** Y. Benjamini and Y. Hochberg, "Controlling the false discovery rate: a practical
and powerful approach to multiple testing", *Journal of the Royal Statistical Society B*, 1995.
Y. Benjamini and D. Yekutieli, "The control of the false discovery rate in multiple testing under
dependency", *Annals of Statistics*, 2001.
R. Wang and A. Ramdas, "False discovery rate control with e-values", *Journal of the Royal
Statistical Society B*, 2022. B. Efron, "Large-scale simultaneous hypothesis testing: the choice
of a null hypothesis", *Journal of the American Statistical Association*, 2004. B. Efron,
"Microarrays, empirical Bayes and the two-groups model", *Statistical Science*, 2008. J. D. Storey,
"A direct approach to false discovery rates", *Journal of the Royal Statistical Society B*, 2002.

## 5. Learning across cases of one kind

**Problem.** Sixteen recurring payments to payees outside the supplier list look alike. One
document about one of them should teach something about the other fifteen.

**Formula.** Let $\theta_f$ be the share of flagged cases of family $f$ that are real, with a Beta
belief. After $c$ confirmed and $d$ cleared cases,

$$
\theta_f \sim \mathrm{Beta}(a, b)
\;\longrightarrow\;
\mathrm{Beta}(a + c,\; b + d),
\qquad
\mathbb{E}[\theta_f] = \frac{a+c}{a+b+c+d},
$$

and every other open case of the family receives the likelihood ratio

$$
\Lambda_{\text{sibling}} = \frac{(a+c)/(b+d)}{a/b},
$$

so the display stays "prior odds times named ratios". The prior is given as a mean and a
pseudo-count $a+b$, the number of observed cases it weighs as much as.

**Choosing with the belief.** *Thompson sampling* draws $\tilde\theta_f$ from each belief and acts
as if the draw were the truth; it explores uncertain families automatically. The *knowledge
gradient* is deterministic and shows its reasoning: the value of asking about case $i$ is

$$
\underbrace{r_i\,p_i\,v_i - c_u}_{\text{what the request itself brings}}
\;+\;
\underbrace{\mathbb{E}_y\big[V(\text{belief after } y)\big] - V(\text{belief now})}_{\text{what its answer teaches}},
$$

where $r_i$ is the probability that one request settles the case, $p_i$ its probability, $v_i$ its
value, $c_u$ the cost of a unit, $y \in \{\text{confirmed}, \text{cleared}, \text{nothing}\}$,
and $V$ the value of what we would do next. Two horizons are implemented: $V$ = the best single
next request (the classical one-step gradient), and $V$ = all siblings that are worth a unit
(right when one answer speaks about many). The learning term is never negative for a typical
member of a family (Jensen), and it is exactly zero when no outcome would change what we do next:
information has value only through the decisions it can change.

**Assumed.** Cases of a family are exchangeable. The practice data show where this fails:
look-alikes and real cases are planted in pairs, and a case cleared for a reason of its own (its
contract terms, its own declaration) says little about its siblings. The engine therefore does not
pass such clearings on; that is a modelling decision, not a theorem. **Guaranteed.** Bayesian
coherence within the model for the plain update: the expected posterior mean equals the prior mean.
The engine skips clearings "for a reason of its own", and with that the family mean can only rise or
stay: an asymmetry, not a theorem. **Not guaranteed.**
Optimality over many steps; the gradient looks one step ahead.

**Example.** Mean 0.23, pseudo-count 4. A confirmed case lifts the family to 0.384 (sibling ratio
2.09), a cleared one lowers it to 0.184 (ratio 0.755). With sixteen open cases and a unit cost of
0.25 persons, the first request does not pay by itself ($0.23 - 0.25 = -0.02$) and pays through its
answer: $+0.031$ on the one-step horizon and $+0.46$ counting all fifteen siblings. At a unit cost
of 0.15 the learning term is zero, because every sibling would be asked whatever the answer.

**References.** W. R. Thompson, "On the likelihood that one unknown probability exceeds another in
view of the evidence of two samples", *Biometrika*, 1933. P. I. Frazier, W. B. Powell and
S. Dayanik, "A knowledge-gradient policy for sequential information collection", *SIAM Journal on
Control and Optimization*, 2008 (independent beliefs). P. I. Frazier, W. B. Powell and S. Dayanik, "The
knowledge-gradient policy for correlated normal beliefs", *INFORMS Journal on Computing*, 2009 (one
measurement updates related alternatives, the case of sibling cases).

## 6. Choosing the next request as an experimental design problem

**Problem.** Which document should the next unit buy, and when is none worth it?

**Information.** For a yes/no question with probability $p$ the entropy is
$h(p) = -p\log_2 p - (1-p)\log_2(1-p)$ bits. If a request settles the case with probability $r$
and says nothing otherwise, the expected information gain (the mutual information between the
truth and the outcome, Lindley's measure of an experiment) is

$$
I = r\,h(p) \ \text{bits for the case itself}, \qquad
\Delta H_{\text{siblings}} = \sum_j \Big( h(p_j) - \mathbb{E}_y\,h\big(p_j(y)\big) \Big) \ \text{for its family}.
$$

Information is largest where we know least ($p = \tfrac12$).

**Value.** The tool is not paid for knowledge but for correct accusations. With a value
$v$ for a correct accusation and a cost $c_f$ for a false one, accusing at probability $p$ is
worth $p\,v - (1-p)\,c_f$, which is positive exactly when

$$
p \;\ge\; p^\ast = \frac{c_f}{c_f + v}.
$$

The expected value of sample information of a request with outcomes $y$ (probabilities $\pi_y$,
posteriors $p_y$) is

$$
\mathrm{EVSI} = \sum_y \pi_y \max\!\big(0,\; p_y v - (1-p_y)c_f\big) \;-\; \max\!\big(0,\; p\,v - (1-p)\,c_f\big) \;\ge\; 0 ,
$$

and the rule is: ask for the request with the largest EVSI per unit, and stop when that is below
the cost of a unit. Under the tool's own constraint (never accuse without a proving document) the
value before a request is zero and the formula collapses to $\mathrm{EVSI} = r\,p\,v$.

Information and value pull in different directions: information prefers the coin-flip case, value
prefers the likely one. The tool ranks by value and uses information (through section 5) where an
answer would redirect later requests.

**Assumed.** The loss $(v, c_f, c_u)$ and the resolution probabilities $r$. **Guaranteed.** EVSI
is never negative, and the threshold $p^\ast$ is optimal for the stated loss. **Not guaranteed.**
That the loss is the organisers': they publish no weights.

**Example.** A fixed threshold of 90 % is the optimal one if a false accusation costs nine times
what a correct one gains; $c_f/v = 3$ gives 75 %, $c_f/v = 19$ gives 95 %. The tool used 90 % until the
morning of the final and uses 50 % since (the auditor's decision of 29 Nov): on the suspicion axis alone
that states $c_f = v$, and it is defensible only because the second threshold carries the protection.
Every link at proof level 3 or 4 so far belonged to a responsible person (section 7: 6 of 6 on the
synthetic companies; 5 of 5 people on the practice case), while 90 % held three of them back. With $r = 0.6$ a
request is worth 0.14 persons at $p = 0.23$, 0.23 at $p = 0.38$ and 0.57 at $p = 0.95$; the
engine's current stop line of 0.15 persons per unit is the statement "a unit is worth 0.15
persons to us".

**References.** D. V. Lindley, "On a measure of the information provided by an experiment",
*Annals of Mathematical Statistics*, 1956. H. Raiffa and R. Schlaifer, *Applied Statistical
Decision Theory*, 1961. R. A. Howard, "Information value theory", *IEEE Transactions on Systems
Science and Cybernetics*, 1966.

## 7. Are the stated probabilities probabilities?

**Problem.** The tool shows "38 %". Of all links shown at 38 %, do 38 % turn out real?

**Measures.** For forecasts $p_i$ and outcomes $y_i \in \{0,1\}$:

$$
\text{Brier} = \frac1n\sum_i (p_i - y_i)^2,
\qquad
\text{log loss} = -\frac1n\sum_i \big[y_i\ln p_i + (1-y_i)\ln(1-p_i)\big],
\qquad
\text{ECE} = \sum_b \frac{n_b}{n}\,\big|\bar p_b - \bar y_b\big| ,
$$

with bins $b$ of forecast probability; the pairs $(\bar p_b, \bar y_b)$ are the reliability
diagram. *Isotonic regression* (pool adjacent violators) fits the best non-decreasing map from
stated to observed probability and so recalibrates without assuming a functional form.

**Measured** with [`evaluation/calibration.py`](../evaluation/calibration.py) on the six synthetic
companies of the red team (204 person-case links, 9 of them real by the organisers' rule; the
script reads the hidden truth, the detection code never does):

| | Brier | skill against the base rate | log loss | ECE |
|---|---|---|---|---|
| always the base rate (4.4 %) | 0.0422 | 0 | 0.181 | |
| stated suspicion | 0.0258 | 0.39 | 0.141 | 0.099 |
| isotonic, fitted on all six (in sample) | 0.0130 | 0.69 | 0.046 | 0.000 |
| isotonic, each company fitted on the other five | 0.0134 | 0.68 | 0.048 | 0.007 |

| stated | links | real |
|---|---|---|
| below 20 % | 172 | 0 |
| 23 to 24 % | 26 | 3 |
| 60 % | 3 | 3 |
| 90 % | 3 | 3 |

The stated values rank correctly and are miscalibrated at both ends: links shown below 20 % were
never real, and links shown at 60 % (proof level 3 with modest ledger suspicion) were always real. By proof level: 0 of 117 at levels 0 and 1, 3 of 81 at level 2, 6 of 6 at levels 3
and 4. Recalibration would have put six links above the 90 % threshold instead of three; with the
threshold at 50 % (since 29 Nov) all six are above it as stated.

**Assumed.** That the labelled companies resemble the one to be audited. They do not fully: they
come from our own red team's generator, not from the organisers'. **Guaranteed.** Nothing beyond
the arithmetic of the scores. **Caveat.** Nine real links are very few; the numbers show the
direction of the error, not its size, and nothing has been tuned to them.

**References.** G. W. Brier, "Verification of forecasts expressed in terms of probability",
*Monthly Weather Review*, 1950. M. Ayer, H. D. Brunk, G. M. Ewing, W. T. Reid and E. Silverman, "An
empirical distribution function for sampling with incomplete information", *Annals of
Mathematical Statistics*, 1955. B. Zadrozny and C. Elkan, "Transforming classifier scores into
accurate multiclass probability estimates", *KDD*, 2002.

## 8. The nearest relative in auditing

Classical audit sampling (ISA 530, monetary unit sampling) fixes a sample in advance and
extrapolates. The closest existing practice to what is described here is the *risk-limiting
audit* of elections: ballots are examined one batch at a time, and the audit stops as soon as the
evidence that the reported outcome is right passes a pre-set risk limit, or else proceeds to a
full hand count. It is a sequential test with exactly the guarantee of section 2. Paper Trail
applies the same idea to a different question (who, not how much) and adds the choice of which
record to examine next. One difference is essential: a risk-limiting audit takes its probability
from the auditor's own random draw, so its bound holds whatever the data are. Paper Trail ranks
instead of drawing at random, so its bound rests on a model: on likelihood ratios that are honest
for an innocent person. The nearest relative in financial auditing is Shekhar et al. (2023), who keep
the randomisation (weighted sampling without replacement) and obtain confidence sequences for the
misstated share that are valid whatever the accuracy of the model that sets the weights. The wider
literature, what auditors' standards say about sampling and materiality, and what we take from it
are in [`RELATED_WORK.md`](RELATED_WORK.md).

**References.** P. B. Stark, "Conservative statistical post-election audits", *Annals of Applied
Statistics*, 2008. M. Lindeman and P. B. Stark, "A gentle introduction to risk-limiting audits",
*IEEE Security & Privacy*, 2012. S. Shekhar, Z. Xu, Z. C. Lipton, P. J. Liang and A. Ramdas,
"Risk-limiting financial audits via weighted sampling without replacement", arXiv:2305.06884, 2023.

## 9. What is implemented, what is wired into the tool, what is still a hand-set number

**Implemented and tested** (`engine/inference.py`, 36 tests including seeded simulations of the
guarantees): everything in sections 1 to 7.

**Wired into the tool today.**

| Part | State |
|---|---|
| Odds times named ratios (section 1) | The exporter does this arithmetic itself. Decibans, dependent groups and the shrink factor are not shown or used yet. |
| Sequential decision, Ville bound (2) | Not used. The tool accuses on two fixed thresholds: suspicion at least 50 % (90 % until 29 Nov) and proof level at least 3. |
| p-value to e-value (3) | Not used. The rules compute exact binomial tails, but only as text; the ranking uses a typed-in ratio per rule. |
| Conservative ratios from counts (3) | Not used. No document ratio has been counted yet. |
| e-BH, false discovery rates (4) | Not used. |
| Beta families (5) | Used, in the engine's own implementation with the same update; plus an "optimism bonus" of half a standard deviation where this document proposes the knowledge gradient. |
| Value of information, stop rule (6) | The engine ranks by suspicion times a damage weight and stops below 0.15 expected persons per unit: the same form as $r\,p\,v$ with $r$ and $v$ implicit. |
| Calibration (7) | Measured by the script; nothing is recalibrated. |

**Still set by hand** (all in `config/engine.json`, all marked preliminary there): the prior odds
(0.05); every rule ratio and every document ratio; the family pseudo-count (4); the optimism bonus
(0.5 standard deviations); the discount for repeated requests (0.5); the stop line (0.15); both
accusation thresholds (50 %, level 3); the damage-weight exponent (0.25) and its limits; the
request caps. New knobs this document introduces and that would also be choices, not measurements:
$\alpha$ and $\beta$, the shrink factor $\rho$ and the grouping of signals, the loss $(v, c_f, c_u)$.

**What could be measured instead of set.** Rule ratios: from the rules' own tail probabilities
(section 3). Document ratios: counted on cases with known outcome, with their confidence bounds
(section 3). Resolution probabilities $r$ per kind of case and the information per document $D$:
from the request ledger. Suspicion: recalibrated on companies with known truth (section 7).

**What protects against a false accusation today** is not any formula above but the proof
table: a person is only ever "ready to accuse" when a requested document refutes the innocent
explanation for that kind of case. The mathematics here would turn that rule into a stated error
rate, on the condition that the document ratios are measured rather than typed.
