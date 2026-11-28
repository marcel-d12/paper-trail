"""The decision core of Paper Trail as mathematics.

Seven small toolkits, each a set of pure functions on numbers (no I/O, no state,
nothing beyond the standard library). ``docs/METHODS.md`` derives every formula,
says what is assumed and what is guaranteed, and gives the references.

1. Weight of evidence: odds, decibans and bits; dependent signals.
2. Sequential decisions: Wald's test, and Ville's inequality for a guarantee that
   survives adaptive choices of documents and of the stopping time.
3. From a rule's p-value to evidence: calibrators that yield valid e-values, the
   Sellke-Bayarri-Berger bound, and conservative likelihood ratios from counted,
   labelled cases.
4. Many candidates at once: e-BH, Benjamini-Hochberg, local and tail-area false
   discovery rates.
5. Learning across cases of one kind: the Beta-Binomial family model, Thompson
   sampling and the one-step knowledge gradient.
6. Choosing the next request as Bayesian experimental design: information gain,
   expected value of sample information, the stopping rule, the accusation
   threshold that follows from an explicit loss.
7. Calibration: Brier score, log loss, expected calibration error, reliability
   bins, isotonic regression.

Nothing here decides anything about a person by itself. The functions turn stated
inputs (likelihood ratios, tail probabilities, error rates, costs) into stated
outputs, so that every number the tool shows can be recomputed by hand.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from statistics import NormalDist
from typing import Iterable, Sequence

_NORMAL = NormalDist()
DECIBANS_PER_BIT = 10 * math.log10(2)  # 3.0103: one bit of evidence is a likelihood ratio of 2


# ---------------------------------------------------------------------------------------------
# 1. Weight of evidence
# ---------------------------------------------------------------------------------------------

def odds_from_probability(p: float) -> float:
    """Odds p / (1 - p).

    >>> odds_from_probability(0.75)
    3.0
    """
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"not a probability: {p}")
    return math.inf if p == 1.0 else p / (1.0 - p)


def probability_from_odds(odds: float) -> float:
    """Probability odds / (1 + odds).

    >>> probability_from_odds(3.0)
    0.75
    """
    if odds < 0:
        raise ValueError(f"odds cannot be negative: {odds}")
    return 1.0 if math.isinf(odds) else odds / (1.0 + odds)


def decibans_from_ratio(ratio: float) -> float:
    """Weight of evidence of a likelihood ratio in decibans: W = 10 log10(LR).

    >>> decibans_from_ratio(10.0)
    10.0
    >>> round(decibans_from_ratio(2.0), 4)
    3.0103
    """
    if ratio < 0:
        raise ValueError(f"a likelihood ratio cannot be negative: {ratio}")
    return -math.inf if ratio == 0 else 10.0 * math.log10(ratio)


def ratio_from_decibans(decibans: float) -> float:
    """Likelihood ratio (or odds) for a weight in decibans.

    >>> ratio_from_decibans(20.0)
    100.0
    """
    return 10.0 ** (decibans / 10.0)


def bits_from_ratio(ratio: float) -> float:
    """Weight of evidence in bits: log2(LR).

    >>> bits_from_ratio(8.0)
    3.0
    """
    if ratio < 0:
        raise ValueError(f"a likelihood ratio cannot be negative: {ratio}")
    return -math.inf if ratio == 0 else math.log2(ratio)


def bits_from_decibans(decibans: float) -> float:
    return decibans / DECIBANS_PER_BIT


def decibans_from_bits(bits: float) -> float:
    return bits * DECIBANS_PER_BIT


def decibans_from_probability(p: float) -> float:
    """Decibans of the odds of a probability; 0 db is even odds.

    >>> decibans_from_probability(0.5)
    0.0
    """
    return decibans_from_ratio(odds_from_probability(p))


def probability_from_decibans(decibans: float) -> float:
    """Probability whose odds weigh the given decibans (a logistic curve in base 10).

    >>> round(probability_from_decibans(10.0), 4)
    0.9091
    """
    if decibans == math.inf:
        return 1.0
    if decibans >= 0:
        return 1.0 / (1.0 + 10.0 ** (-decibans / 10.0))
    odds = 10.0 ** (decibans / 10.0)
    return odds / (1.0 + odds)


def total_weight(prior_odds: float, ratios: Iterable[float]) -> float:
    """Decibans of the posterior odds: the weight of the prior plus the weight of every fact.

    Posterior odds = prior odds x LR_1 x ... x LR_n, so in log units the weights add.

    >>> round(total_weight(0.05, [8, 3]), 3)
    0.792
    """
    return decibans_from_ratio(prior_odds) + sum(decibans_from_ratio(r) for r in ratios)


def posterior_probability(prior_odds: float, ratios: Iterable[float]) -> float:
    """Posterior probability from prior odds and independent likelihood ratios.

    >>> round(posterior_probability(0.05, [8, 3]), 4)
    0.5455
    """
    return probability_from_decibans(total_weight(prior_odds, ratios))


def shrink_dependent(weights: Sequence[tuple[str | None, float]], rho: float = 0.0) -> list[float]:
    """Counted weight of each signal when signals of one declared group are not independent.

    ``weights`` holds (group, decibans). Within a group the weight with the largest absolute value
    counts in full and every other one is multiplied by ``rho``; a signal with group ``None`` is
    independent of everything and counts in full. ``rho = 1`` is the naive product of ratios,
    ``rho = 0`` says "the signals of a group are one observation seen several times".
    This is an interpolation between two exact end points, not a bound.

    >>> shrink_dependent([("payee", 9.0), ("payee", 4.8), (None, 3.0)], rho=0.25)
    [9.0, 1.2, 3.0]
    """
    if not 0.0 <= rho <= 1.0:
        raise ValueError(f"rho must lie in [0, 1]: {rho}")
    strongest: dict[str, int] = {}
    for index, (group, weight) in enumerate(weights):
        if group is None:
            continue
        if group not in strongest or abs(weight) > abs(weights[strongest[group]][1]):
            strongest[group] = index
    return [weight if group is None or strongest[group] == index else rho * weight
            for index, (group, weight) in enumerate(weights)]


def combine_dependent(weights: Sequence[tuple[str | None, float]], rho: float = 0.0) -> float:
    """Total weight in decibans of signals that are dependent within declared groups.

    >>> combine_dependent([("payee", 9.0), ("payee", 4.8), (None, 3.0)], rho=0.25)
    13.2
    """
    return sum(shrink_dependent(weights, rho))


# ---------------------------------------------------------------------------------------------
# 2. Sequential decisions
# ---------------------------------------------------------------------------------------------

ACCUSE, CLEAR, CONTINUE = "accuse", "clear", "continue"


def _check_error_rates(alpha: float, beta: float) -> None:
    if not (0.0 < alpha < 1.0 and 0.0 < beta < 1.0 and alpha + beta < 1.0):
        raise ValueError(f"need 0 < alpha, beta and alpha + beta < 1: alpha={alpha}, beta={beta}")


def sprt_bounds(alpha: float, beta: float) -> tuple[float, float]:
    """Wald's bounds (A, B) on the log likelihood ratio, in natural units.

    alpha: tolerated probability of accusing an innocent person; beta: of clearing a guilty one.
    Accuse at log LR >= A = ln((1 - beta) / alpha), clear at log LR <= B = ln(beta / (1 - alpha)).

    >>> tuple(round(x, 3) for x in sprt_bounds(0.01, 0.2))
    (4.382, -1.599)
    """
    _check_error_rates(alpha, beta)
    return math.log((1.0 - beta) / alpha), math.log(beta / (1.0 - alpha))


def sprt_bounds_decibans(alpha: float, beta: float) -> tuple[float, float]:
    """The same bounds as weights of evidence in decibans.

    >>> tuple(round(x, 2) for x in sprt_bounds_decibans(0.01, 0.2))
    (19.03, -6.95)
    """
    upper, lower = sprt_bounds(alpha, beta)
    scale = 10.0 / math.log(10.0)
    return upper * scale, lower * scale


def sprt_decision(log_ratio: float, alpha: float, beta: float) -> str:
    """Decision of the sequential probability ratio test for a running log likelihood ratio (natural units).

    >>> sprt_decision(math.log(100), 0.01, 0.2), sprt_decision(0.0, 0.01, 0.2), sprt_decision(-2.0, 0.01, 0.2)
    ('accuse', 'continue', 'clear')
    """
    upper, lower = sprt_bounds(alpha, beta)
    if log_ratio >= upper:
        return ACCUSE
    if log_ratio <= lower:
        return CLEAR
    return CONTINUE


def ville_threshold(alpha: float) -> float:
    """Evidence factor 1 / alpha.

    A likelihood ratio (more generally an e-process) is a nonnegative martingale with expectation at
    most 1 if the person is innocent. Ville's inequality: P(it EVER reaches 1 / alpha) <= alpha,
    whatever rule chose the documents and whenever one stops.

    >>> ville_threshold(0.01)
    100.0
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must lie in (0, 1): {alpha}")
    return 1.0 / alpha


def anytime_valid_decision(evidence: float, alpha: float) -> bool:
    """True when the running evidence (product of likelihood ratios or e-values) has reached 1 / alpha.

    >>> anytime_valid_decision(120.0, 0.01), anytime_valid_decision(80.0, 0.01)
    (True, False)
    """
    return evidence >= ville_threshold(alpha)


def anytime_valid_p_value(largest_evidence_so_far: float) -> float:
    """A p-value that stays valid under optional stopping: 1 / (largest evidence seen so far), capped at 1.

    >>> anytime_valid_p_value(250.0)
    0.004
    """
    if largest_evidence_so_far <= 1.0:
        return 1.0
    return 1.0 / largest_evidence_so_far


def binary_divergence(x: float, y: float) -> float:
    """Kullback-Leibler divergence d(x || y) between two coins, in natural units.

    >>> round(binary_divergence(0.8, 0.01), 3)
    3.186
    """
    if not (0.0 <= x <= 1.0 and 0.0 < y < 1.0):
        raise ValueError("need 0 <= x <= 1 and 0 < y < 1")
    total = 0.0
    if x > 0:
        total += x * math.log(x / y)
    if x < 1:
        total += (1.0 - x) * math.log((1.0 - x) / (1.0 - y))
    return total


def mean_information(ratios: Iterable[float]) -> float:
    """Mean of ln LR over observed documents: an estimate of the information per document (natural units).

    Taken over documents of cases that turned out real it estimates D(guilty || innocent).

    >>> round(mean_information([6, 30, 6]), 3)
    2.328
    """
    logs = [math.log(r) for r in ratios]
    if not logs:
        raise ValueError("no ratios given")
    return sum(logs) / len(logs)


def expected_documents(alpha: float, beta: float, information_if_guilty: float,
                       information_if_innocent: float | None = None) -> dict[str, float]:
    """Wald's approximation for the expected number of documents until the test decides.

    information_if_guilty is D_1 = E[ln LR | guilty], information_if_innocent is D_0 = E[-ln LR | innocent],
    both per document in natural units (Kullback-Leibler divergences). Returned:
    E[N | guilty] ~ d(1 - beta || alpha) / D_1 and E[N | innocent] ~ d(alpha || 1 - beta) / D_0.
    For independent documents these are also lower bounds for ANY sequential test with these error rates.

    >>> {k: round(v, 2) for k, v in expected_documents(0.01, 0.2, 2.3, 1.2).items()}
    {'if_guilty': 1.39, 'if_innocent': 1.28}
    """
    _check_error_rates(alpha, beta)
    if information_if_guilty <= 0:
        raise ValueError("the information per document must be positive")
    result = {"if_guilty": binary_divergence(1.0 - beta, alpha) / information_if_guilty}
    if information_if_innocent is not None:
        if information_if_innocent <= 0:
            raise ValueError("the information per document must be positive")
        result["if_innocent"] = binary_divergence(alpha, 1.0 - beta) / information_if_innocent
    return result


def minimum_documents(alpha: float, information_per_document: float) -> float:
    """Units per accusation under the one-sided rule "accuse at 1 / alpha": about ln(1 / alpha) / D documents.

    >>> round(minimum_documents(0.01, 2.3), 2)
    2.0
    """
    if information_per_document <= 0:
        raise ValueError("the information per document must be positive")
    return math.log(ville_threshold(alpha)) / information_per_document


# ---------------------------------------------------------------------------------------------
# 3. From a rule's p-value to evidence
# ---------------------------------------------------------------------------------------------

def binomial_tail(k: int, n: int, p0: float) -> float:
    """Exact P(X >= k) for X ~ Binomial(n, p0): the tail probability the statistical rules report.

    >>> round(binomial_tail(9, 27, 0.03), 12)
    5.6433e-08
    """
    if not (0 <= p0 <= 1 and n >= 0):
        raise ValueError("need 0 <= p0 <= 1 and n >= 0")
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    if p0 == 0.0:
        return 0.0
    if p0 == 1.0:
        return 1.0
    log_p, log_q = math.log(p0), math.log1p(-p0)
    total = 0.0
    for i in range(k, n + 1):
        total += math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_p + (n - i) * log_q)
    return min(1.0, total)


def p_to_e(p: float, kappa: float = 0.5) -> float:
    """Calibrator e = kappa * p^(kappa - 1): turns a p-value into an e-value that is valid under the null.

    Valid because the function is decreasing and integrates to 1 over [0, 1]; kappa in (0, 1) must be
    chosen before looking at p.

    >>> p_to_e(0.0001, 0.5)
    50.0
    """
    if not 0.0 < kappa < 1.0:
        raise ValueError(f"kappa must lie in (0, 1): {kappa}")
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"not a p-value: {p}")
    return math.inf if p == 0.0 else kappa * p ** (kappa - 1.0)


def p_to_e_integrated(p: float) -> float:
    """Calibrator averaged over kappa: e = (1 - p + p ln p) / (p (ln p)^2). No parameter to choose.

    It is the integral of kappa * p^(kappa - 1) over kappa in (0, 1), hence again decreasing with integral 1.

    >>> round(p_to_e_integrated(1e-6), 1)
    5239.1
    >>> p_to_e_integrated(1.0)
    0.5
    """
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"not a p-value: {p}")
    if p == 0.0:
        return math.inf
    if p > 1.0 - 1e-6:  # limit at p = 1, where numerator and denominator both vanish
        return 0.5
    log_p = math.log(p)
    return (1.0 - p + p * log_p) / (p * log_p * log_p)


def sellke_bound(p: float) -> float:
    """Sellke-Bayarri-Berger bound: the largest Bayes factor against the null that a p-value can support.

    1 / (-e p ln p) for p < 1/e, and 1 otherwise. It is the supremum over kappa of the calibrator above,
    so it is an upper bound on what any of them returns, not itself a valid e-value.

    >>> round(sellke_bound(0.05), 2)
    2.46
    >>> round(sellke_bound(1e-6), 0)
    26628.0
    """
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"not a p-value: {p}")
    if p == 0.0:
        return math.inf
    if p >= 1.0 / math.e:
        return 1.0
    return 1.0 / (-math.e * p * math.log(p))


def merge_e_values_independent(e_values: Iterable[float]) -> float:
    """Product: valid when each e-value has conditional expectation at most 1 given the earlier ones.

    >>> merge_e_values_independent([50.0, 6.0, 30.0])
    9000.0
    """
    product = 1.0
    for e in e_values:
        if e < 0:
            raise ValueError("an e-value cannot be negative")
        product *= e
    return product


def merge_e_values_dependent(e_values: Sequence[float]) -> float:
    """Arithmetic mean: an e-value under ANY dependence between the inputs.

    >>> merge_e_values_dependent([50.0, 6.0, 30.0, 2.0])
    22.0
    """
    values = list(e_values)
    if not values:
        raise ValueError("no e-values given")
    if min(values) < 0:
        raise ValueError("an e-value cannot be negative")
    return sum(values) / len(values)


def _solve_increasing(function, target: float, low: float = 0.0, high: float = 1.0) -> float:
    """The x in [low, high] where an increasing function crosses the target (bisection)."""
    for _ in range(80):
        middle = (low + high) / 2.0
        if function(middle) < target:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def proportion_lower_bound(k: int, n: int, delta: float = 0.05) -> float:
    """Exact (Clopper-Pearson) lower confidence bound for a proportion: k hits in n independent trials.

    With probability at least 1 - delta the true proportion is at least the returned value.

    >>> proportion_lower_bound(0, 40), round(proportion_lower_bound(9, 10), 3)
    (0.0, 0.606)
    """
    if not (0 <= k <= n and n > 0 and 0.0 < delta < 1.0):
        raise ValueError("need 0 <= k <= n, n > 0 and 0 < delta < 1")
    if k == 0:
        return 0.0
    return _solve_increasing(lambda p: binomial_tail(k, n, p), delta)


def proportion_upper_bound(k: int, n: int, delta: float = 0.05) -> float:
    """Exact upper confidence bound for a proportion. For k = 0 it is about 3 / n at delta = 0.05 ("rule of three").

    >>> round(proportion_upper_bound(0, 40), 4), round(3 / 40, 4)
    (0.0722, 0.075)
    """
    if not (0 <= k <= n and n > 0 and 0.0 < delta < 1.0):
        raise ValueError("need 0 <= k <= n, n > 0 and 0 < delta < 1")
    if k == n:
        return 1.0
    return _solve_increasing(lambda p: binomial_tail(k + 1, n, p), 1.0 - delta)


def likelihood_ratio_bounds(with_fact_guilty: int, guilty: int, with_fact_innocent: int, innocent: int,
                            delta: float = 0.05) -> tuple[float, float]:
    """Conservative bounds on a likelihood ratio from counted, labelled cases.

    The fact was seen in ``with_fact_guilty`` of ``guilty`` cases that were real and in ``with_fact_innocent``
    of ``innocent`` cases that were not. Returned: (low, high) such that the true ratio
    P(fact | guilty) / P(fact | innocent) lies above ``low`` with probability at least 1 - 2 delta, and below
    ``high`` likewise. Use ``low`` for a fact that incriminates and ``high`` for one that exonerates: a ratio
    that is too favourable to the accusation would void every guarantee built on it.

    >>> low, high = likelihood_ratio_bounds(9, 10, 0, 40)
    >>> round(low, 1), high
    (8.4, inf)
    """
    low_guilty, high_guilty = proportion_lower_bound(with_fact_guilty, guilty, delta), proportion_upper_bound(with_fact_guilty, guilty, delta)
    low_innocent, high_innocent = proportion_lower_bound(with_fact_innocent, innocent, delta), proportion_upper_bound(with_fact_innocent, innocent, delta)
    low = low_guilty / high_innocent if high_innocent > 0 else math.inf
    high = high_guilty / low_innocent if low_innocent > 0 else math.inf
    return low, high


# ---------------------------------------------------------------------------------------------
# 4. Many candidates at once
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Selection:
    """Result of a multiple-testing procedure: the indices selected, how many, and the cut-off that applied."""

    selected: tuple[int, ...]
    count: int
    threshold: float | None  # smallest e-value (e-BH) or largest p-value (BH) that still passes; None if nothing does


def e_bh(e_values: Sequence[float], alpha: float, m: int | None = None) -> Selection:
    """The e-BH procedure: false discovery rate at most alpha under arbitrary dependence.

    Sort the e-values in decreasing order, find the largest k with e_(k) >= m / (alpha k) and select the
    k candidates with the largest e-values. ``m`` is the number of candidates under test; pass it when
    candidates without any evidence are left out of ``e_values`` (they count in m all the same).

    >>> result = e_bh([200, 60, 30, 1, 0.5], alpha=0.1)
    >>> result.selected, result.count, round(result.threshold, 3)
    ((0, 1, 2), 3, 16.667)
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must lie in (0, 1): {alpha}")
    total = len(e_values) if m is None else m
    if total < len(e_values):
        raise ValueError("m cannot be smaller than the number of e-values given")
    order = sorted(range(len(e_values)), key=lambda i: (-e_values[i], i))
    best = 0
    for rank, index in enumerate(order, start=1):
        if e_values[index] >= total / (alpha * rank):
            best = rank
    if best == 0:
        return Selection((), 0, None)
    return Selection(tuple(sorted(order[:best])), best, total / (alpha * best))


def benjamini_hochberg(p_values: Sequence[float], alpha: float, m: int | None = None) -> Selection:
    """Benjamini-Hochberg: largest k with p_(k) <= alpha k / m; valid for independent or positively dependent tests.

    >>> result = benjamini_hochberg([0.001, 0.011, 0.02, 0.5, 0.9], alpha=0.05)
    >>> result.selected, result.count, round(result.threshold, 6)
    ((0, 1, 2), 3, 0.03)
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must lie in (0, 1): {alpha}")
    total = len(p_values) if m is None else m
    if total < len(p_values):
        raise ValueError("m cannot be smaller than the number of p-values given")
    order = sorted(range(len(p_values)), key=lambda i: (p_values[i], i))
    best = 0
    for rank, index in enumerate(order, start=1):
        if p_values[index] <= alpha * rank / total:
            best = rank
    if best == 0:
        return Selection((), 0, None)
    return Selection(tuple(sorted(order[:best])), best, alpha * best / total)


def z_from_p(p: float) -> float:
    """One-sided z-score of a tail probability: z = Phi^-1(1 - p), so a small p gives a large z.

    >>> round(z_from_p(0.025), 2)
    1.96
    """
    clipped = min(max(p, 1e-300), 1.0 - 1e-16)
    return -_NORMAL.inv_cdf(clipped)


def p_from_z(z: float) -> float:
    """Upper tail probability of a standard normal z-score.

    >>> round(p_from_z(1.96), 3)
    0.025
    """
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def estimate_null_proportion(p_values: Sequence[float], lam: float = 0.5) -> float:
    """Storey's estimate of the share of true nulls: #{p > lam} / (m (1 - lam)), capped at 1.

    Assumes null p-values are uniform (conservative, i.e. too large, if they are stochastically larger)
    and that hardly any true anomaly has p > lam.

    >>> estimate_null_proportion([0.001, 0.2, 0.6, 0.7, 0.9, 0.95], lam=0.5)
    1.0
    """
    if not 0.0 < lam < 1.0:
        raise ValueError(f"lam must lie in (0, 1): {lam}")
    if not p_values:
        raise ValueError("no p-values given")
    return min(1.0, sum(1 for p in p_values if p > lam) / (len(p_values) * (1.0 - lam)))


def q_values(p_values: Sequence[float], pi0: float | None = None) -> list[float]:
    """Tail-area false discovery rate of each test (its q-value): min over t >= p of pi0 m t / #{p_j <= t}.

    1 - q is a lower estimate of "share of real anomalies among everything at least this extreme".

    >>> [round(q, 4) for q in q_values([0.001, 0.011, 0.02, 0.5, 0.9], pi0=1.0)]
    [0.005, 0.0275, 0.0333, 0.625, 0.9]
    """
    m = len(p_values)
    if m == 0:
        return []
    share = estimate_null_proportion(p_values) if pi0 is None else pi0
    order = sorted(range(m), key=lambda i: (p_values[i], i))
    result = [1.0] * m
    running = 1.0
    for rank in range(m, 0, -1):
        index = order[rank - 1]
        running = min(running, share * m * p_values[index] / rank)
        result[index] = min(1.0, running)
    return result


def _bandwidth(values: Sequence[float]) -> float:
    """Silverman's rule of thumb for a Gaussian kernel."""
    n = len(values)
    mean = sum(values) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / max(1, n - 1))
    ordered = sorted(values)
    iqr = ordered[min(n - 1, (3 * n) // 4)] - ordered[n // 4]
    spread = min(sd, iqr / 1.34) if iqr > 0 else sd
    return max(0.9 * spread * n ** (-0.2), 1e-3)


def local_fdr(z_scores: Sequence[float], pi0: float | None = None, bandwidth: float | None = None,
              one_sided: bool = True) -> list[float]:
    """Efron's local false discovery rate of each z-score: fdr(z) = pi0 phi(z) / f(z), capped at 1.

    Two-groups model: a z-score is null (standard normal, the "theoretical null") with probability pi0
    and comes from an unknown non-null density otherwise; f is the mixture density, estimated here by a
    Gaussian kernel density. 1 - fdr(z) estimates "probability that this flagged item is a real anomaly".
    ``one_sided`` sets fdr = 1 for z <= 0 (only the upper tail is an anomaly for our tests).
    Suited to a few hundred tests; the estimate is rough in the far tail where no other z-score lies.
    """
    m = len(z_scores)
    if m == 0:
        return []
    share = estimate_null_proportion([p_from_z(z) for z in z_scores]) if pi0 is None else pi0
    h = _bandwidth(z_scores) if bandwidth is None else bandwidth
    norm = 1.0 / (m * h * math.sqrt(2.0 * math.pi))
    result = []
    for z in z_scores:
        if one_sided and z <= 0:
            result.append(1.0)
            continue
        density = norm * sum(math.exp(-0.5 * ((z - other) / h) ** 2) for other in z_scores)
        null = share * math.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)
        result.append(min(1.0, null / density) if density > 0 else 1.0)
    return result


# ---------------------------------------------------------------------------------------------
# 5. Learning across cases of one kind
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class BetaFamily:
    """Beta(a, b) belief about theta = "a flagged case of this kind is real".

    >>> family = BetaFamily(1.0, 3.0)
    >>> family.mean, family.update(confirmed=1).mean, family.sibling_ratio(confirmed=1)
    (0.25, 0.4, 2.0)
    """

    a: float
    b: float

    def __post_init__(self) -> None:
        if self.a <= 0 or self.b <= 0:
            raise ValueError("a Beta distribution needs a > 0 and b > 0")

    @classmethod
    def from_mean(cls, mean: float, pseudo_count: float) -> "BetaFamily":
        """Belief with the given mean that weighs as much as ``pseudo_count`` observed cases."""
        if not (0.0 < mean < 1.0 and pseudo_count > 0):
            raise ValueError("need 0 < mean < 1 and pseudo_count > 0")
        return cls(mean * pseudo_count, (1.0 - mean) * pseudo_count)

    @property
    def mean(self) -> float:
        return self.a / (self.a + self.b)

    @property
    def variance(self) -> float:
        n = self.a + self.b
        return self.a * self.b / (n * n * (n + 1.0))

    @property
    def sd(self) -> float:
        return math.sqrt(self.variance)

    @property
    def odds(self) -> float:
        return self.a / self.b

    def update(self, confirmed: int = 0, cleared: int = 0) -> "BetaFamily":
        """Posterior after outcomes: Beta(a + confirmed, b + cleared)."""
        if confirmed < 0 or cleared < 0:
            raise ValueError("counts cannot be negative")
        return BetaFamily(self.a + confirmed, self.b + cleared)

    def sibling_ratio(self, confirmed: int = 0, cleared: int = 0) -> float:
        """Likelihood ratio the outcomes imply for every other open case of the family: new odds / old odds."""
        return self.update(confirmed, cleared).odds / self.odds

    def probability(self, odds_modifier: float = 1.0) -> float:
        """Probability of one case: the family mean, moved by the case's own odds factor (1 = a typical member)."""
        return probability_from_odds(self.odds * odds_modifier)

    def thompson_sample(self, rng: random.Random) -> float:
        """One draw of theta from the belief (Thompson sampling: act as if the draw were the truth)."""
        return rng.betavariate(self.a, self.b)


@dataclass(frozen=True)
class OpenCase:
    """An open case as the request selection sees it."""

    family: str
    value: float = 1.0           # what proving it is worth (persons, possibly weighted by damage)
    odds_modifier: float = 1.0   # the case's own factor on the family odds
    resolution: float = 1.0      # probability that one request settles the case (from experience per kind)


def _plan_value(cases: Sequence[OpenCase], families: dict[str, BetaFamily], unit_cost: float, skip: int,
                horizon: str) -> float:
    """Net expected gain of what we would do next with the other cases.

    horizon "next": the best single next request, or 0 if stopping is better.
    horizon "all":  every other case that is worth a unit at today's belief, each asked once.
    """
    gains = []
    for index, case in enumerate(cases):
        if index == skip:
            continue
        p = families[case.family].probability(case.odds_modifier)
        gains.append(case.resolution * p * case.value - unit_cost)
    if horizon == "next":
        return max([0.0] + gains)
    return sum(g for g in gains if g > 0)


def knowledge_gradient(index: int, cases: Sequence[OpenCase], families: dict[str, BetaFamily],
                       unit_cost: float = 0.0, horizon: str = "next") -> dict[str, float]:
    """One-step knowledge gradient of asking about ``cases[index]``.

    immediate: resolution x probability x value - unit cost (what the request itself is expected to bring).
    learning:  E over the outcome [value of what we would do next] - the same value today, where the outcome
               (confirmed, cleared, or nothing learned) updates the family and with it every sibling.
               It is zero whenever no outcome would change what we do next.
    total:     immediate + learning.

    ``horizon="next"`` values only the single best request that follows (the classical one-step gradient);
    ``horizon="all"`` values every sibling that the answer would make worth a unit, which is what matters
    when one answer speaks about many similar cases.

    >>> families = {"payee": BetaFamily.from_mean(0.2, 2.0)}
    >>> cases = [OpenCase("payee"), OpenCase("payee"), OpenCase("payee")]
    >>> {k: round(v, 3) for k, v in knowledge_gradient(0, cases, families, unit_cost=0.3).items()}
    {'immediate': -0.1, 'learning': 0.033, 'total': -0.067}
    >>> {k: round(v, 3) for k, v in knowledge_gradient(0, cases, families, unit_cost=0.3, horizon="all").items()}
    {'immediate': -0.1, 'learning': 0.067, 'total': -0.033}
    """
    if not 0 <= index < len(cases):
        raise IndexError("no such case")
    if horizon not in ("next", "all"):
        raise ValueError("horizon must be 'next' or 'all'")
    case = cases[index]
    family = families[case.family]
    p = family.probability(case.odds_modifier)
    r = case.resolution
    today = _plan_value(cases, families, unit_cost, index, horizon)
    after = 0.0
    for chance, outcome in ((r * p, {"confirmed": 1}), (r * (1.0 - p), {"cleared": 1}), (1.0 - r, {})):
        if chance <= 0:
            continue
        updated = dict(families)
        updated[case.family] = family.update(**outcome)
        after += chance * _plan_value(cases, updated, unit_cost, index, horizon)
    immediate = r * p * case.value - unit_cost
    learning = after - today
    return {"immediate": immediate, "learning": learning, "total": immediate + learning}


# ---------------------------------------------------------------------------------------------
# 6. Choosing the next request as Bayesian experimental design
# ---------------------------------------------------------------------------------------------

def binary_entropy(p: float) -> float:
    """Entropy of a yes/no question in bits: h(p) = -p log2 p - (1 - p) log2(1 - p).

    >>> binary_entropy(0.5), binary_entropy(1.0)
    (1.0, 0.0)
    """
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"not a probability: {p}")
    if p in (0.0, 1.0):
        return 0.0
    return -(p * math.log2(p) + (1.0 - p) * math.log2(1.0 - p))


def expected_information_gain(p: float, resolution: float = 1.0) -> float:
    """Mutual information (bits) between "is this case real" and the outcome of one request.

    The request settles the case with probability ``resolution`` and says nothing otherwise, so the
    expected drop in entropy is resolution x h(p). Largest for the cases we are least sure about.

    >>> expected_information_gain(0.5, 0.6)
    0.6
    """
    if not 0.0 <= resolution <= 1.0:
        raise ValueError(f"resolution must lie in [0, 1]: {resolution}")
    return resolution * binary_entropy(p)


def family_information_gain(family: BetaFamily, siblings: int, odds_modifier: float = 1.0,
                            resolution: float = 1.0) -> float:
    """Expected drop (bits) in the entropy of ``siblings`` typical open cases of the family when one of its
    cases is asked about: what one answer teaches about the others.

    >>> round(family_information_gain(BetaFamily.from_mean(0.2, 2.0), siblings=15), 3)
    1.04
    """
    if siblings < 0:
        raise ValueError("siblings cannot be negative")
    p = family.probability(odds_modifier)
    before = binary_entropy(family.mean)
    after = (resolution * p * binary_entropy(family.update(confirmed=1).mean)
             + resolution * (1.0 - p) * binary_entropy(family.update(cleared=1).mean)
             + (1.0 - resolution) * before)
    return siblings * (before - after)


def accusation_threshold(cost_false: float, value_correct: float) -> float:
    """Probability above which accusing has positive expected value: p* = c_false / (c_false + v_correct).

    From p v - (1 - p) c >= 0. A false accusation three times as costly as a correct one is valuable
    gives p* = 0.75.

    >>> accusation_threshold(3.0, 1.0)
    0.75
    """
    if cost_false < 0 or value_correct <= 0:
        raise ValueError("need cost_false >= 0 and value_correct > 0")
    return cost_false / (cost_false + value_correct)


def action_value(p: float, value_correct: float = 1.0, cost_false: float = 1.0) -> float:
    """Expected value of the better of "accuse" and "do not accuse" at probability p.

    >>> action_value(0.9, 1.0, 3.0), action_value(0.5, 1.0, 3.0)
    (0.6, 0.0)
    """
    return max(0.0, round(p * value_correct - (1.0 - p) * cost_false, 12))


def evsi(prior: float, outcomes: Sequence[tuple[float, float]], value_correct: float = 1.0,
         cost_false: float = 1.0) -> float:
    """Expected value of sample information for a request with the given outcomes.

    ``outcomes`` holds (probability of the outcome, posterior probability after it); the probabilities sum
    to 1 and the posteriors average to the prior. EVSI = E[value of the best action after the answer]
    - value of the best action now. Never negative: information cannot hurt a rational decision.

    >>> round(evsi(0.9, [(0.9, 1.0), (0.1, 0.0)], value_correct=1.0, cost_false=3.0), 6)
    0.3
    """
    total = sum(chance for chance, _ in outcomes)
    if abs(total - 1.0) > 1e-9:
        raise ValueError("the outcome probabilities must sum to 1")
    after = sum(chance * action_value(posterior, value_correct, cost_false) for chance, posterior in outcomes)
    return max(0.0, after - action_value(prior, value_correct, cost_false))


def evsi_resolving(p: float, resolution: float = 1.0, value_correct: float = 1.0, cost_false: float = 1.0,
                   accuse_without_document: bool = False) -> float:
    """EVSI of a request that settles the case with probability ``resolution`` and says nothing otherwise.

    With the tool's own rule (never accuse without a document that proves it) the value before the request is 0
    and the request is worth resolution x p x v_correct. If accusing on suspicion alone were allowed, the
    request would only be worth the false accusations it prevents.

    >>> evsi_resolving(0.4, resolution=0.5, value_correct=1.0)
    0.2
    >>> round(evsi_resolving(0.9, 1.0, 1.0, 3.0, accuse_without_document=True), 6)
    0.3
    """
    if not (0.0 <= p <= 1.0 and 0.0 <= resolution <= 1.0):
        raise ValueError("p and resolution must lie in [0, 1]")
    without = action_value(p, value_correct, cost_false) if accuse_without_document else 0.0
    return max(0.0, resolution * p * value_correct + (1.0 - resolution) * without - without)


def should_stop(best_value_of_information: float, unit_cost: float) -> bool:
    """Stop when the best request is expected to bring less than a unit costs.

    >>> should_stop(0.12, 0.15), should_stop(0.4, 0.15)
    (True, False)
    """
    return best_value_of_information < unit_cost


# ---------------------------------------------------------------------------------------------
# 7. Calibration and evaluation
# ---------------------------------------------------------------------------------------------

def _check_forecasts(probabilities: Sequence[float], labels: Sequence[int]) -> None:
    if len(probabilities) != len(labels) or not probabilities:
        raise ValueError("need as many labels as probabilities, and at least one")
    if any(not 0.0 <= p <= 1.0 for p in probabilities) or any(label not in (0, 1) for label in labels):
        raise ValueError("probabilities must lie in [0, 1] and labels must be 0 or 1")


def brier_score(probabilities: Sequence[float], labels: Sequence[int]) -> float:
    """Mean squared error of the forecast: 0 is perfect, 0.25 is what always saying 50 % scores.

    >>> brier_score([0.9, 0.2, 0.6], [1, 0, 0])
    0.13666666666666666
    """
    _check_forecasts(probabilities, labels)
    return sum((p - y) ** 2 for p, y in zip(probabilities, labels)) / len(labels)


def log_loss(probabilities: Sequence[float], labels: Sequence[int], eps: float = 1e-12) -> float:
    """Mean negative log likelihood in natural units; punishes confident errors without limit (clipped at eps).

    >>> round(log_loss([0.9, 0.2, 0.6], [1, 0, 0]), 4)
    0.4149
    """
    _check_forecasts(probabilities, labels)
    total = 0.0
    for p, y in zip(probabilities, labels):
        clipped = min(max(p, eps), 1.0 - eps)
        total -= math.log(clipped) if y else math.log(1.0 - clipped)
    return total / len(labels)


def reliability_bins(probabilities: Sequence[float], labels: Sequence[int], bins: int = 10) -> list[dict]:
    """Reliability diagram as data: per bin of forecast probability, how many, the mean forecast, the observed rate.

    >>> reliability_bins([0.05, 0.08, 0.92], [0, 1, 1], bins=2)
    [{'low': 0.0, 'high': 0.5, 'count': 2, 'mean_forecast': 0.065, 'observed': 0.5}, {'low': 0.5, 'high': 1.0, 'count': 1, 'mean_forecast': 0.92, 'observed': 1.0}]
    """
    _check_forecasts(probabilities, labels)
    if bins < 1:
        raise ValueError("need at least one bin")
    grouped: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for p, y in zip(probabilities, labels):
        grouped[min(bins - 1, int(p * bins))].append((p, y))
    result = []
    for index, members in enumerate(grouped):
        if not members:
            continue
        result.append({"low": index / bins, "high": (index + 1) / bins, "count": len(members),
                       "mean_forecast": round(sum(p for p, _ in members) / len(members), 6),
                       "observed": round(sum(y for _, y in members) / len(members), 6)})
    return result


def expected_calibration_error(probabilities: Sequence[float], labels: Sequence[int], bins: int = 10) -> float:
    """Average gap between forecast and observed rate over the bins, weighted by how many forecasts a bin holds.

    >>> round(expected_calibration_error([0.05, 0.08, 0.92], [0, 1, 1], bins=2), 4)
    0.3167
    """
    rows = reliability_bins(probabilities, labels, bins)
    total = sum(row["count"] for row in rows)
    return sum(row["count"] * abs(row["mean_forecast"] - row["observed"]) for row in rows) / total


@dataclass(frozen=True)
class IsotonicFit:
    """A non-decreasing step function fitted by pooling adjacent violators.

    ``blocks`` holds (lowest x, highest x, fitted value, weight) in increasing order of x.
    """

    blocks: tuple[tuple[float, float, float, float], ...]

    def predict(self, x: float) -> float:
        """Fitted value at x: the block's value inside a block, a straight line between two blocks, flat outside."""
        blocks = self.blocks
        if x <= blocks[0][0]:
            return blocks[0][2]
        if x >= blocks[-1][1]:
            return blocks[-1][2]
        for left, right in zip(blocks, blocks[1:]):
            if x <= left[1]:
                return left[2]
            if x < right[0]:
                share = (x - left[1]) / (right[0] - left[1])
                return left[2] + share * (right[2] - left[2])
        return blocks[-1][2]


def isotonic_regression(xs: Sequence[float], ys: Sequence[float], weights: Sequence[float] | None = None) -> IsotonicFit:
    """Least-squares non-decreasing fit of y on x (pool adjacent violators).

    Used to recalibrate suspicion: x is the stated probability, y is 1 if the case was real, and the fit
    is the monotone map from stated to observed probability.

    >>> fit = isotonic_regression([0.1, 0.2, 0.3, 0.4], [1, 0, 1, 1])
    >>> [fit.predict(x) for x in (0.1, 0.2, 0.3, 0.4)]
    [0.5, 0.5, 1.0, 1.0]
    """
    if len(xs) != len(ys) or not xs:
        raise ValueError("need as many ys as xs, and at least one")
    ws = [1.0] * len(xs) if weights is None else list(weights)
    if len(ws) != len(xs) or any(w <= 0 for w in ws):
        raise ValueError("weights must be positive and as many as the xs")
    points: list[list[float]] = []  # [lowest x, highest x, weighted sum of y, weight]
    for x, y, w in sorted(zip(xs, ys, ws)):
        if points and points[-1][1] == x:  # equal x: one point with the weighted mean
            points[-1][2] += w * y
            points[-1][3] += w
        else:
            points.append([x, x, w * y, w])
    stack: list[list[float]] = []
    for block in points:
        stack.append(block)
        while len(stack) > 1 and stack[-2][2] / stack[-2][3] > stack[-1][2] / stack[-1][3]:
            upper = stack.pop()
            stack[-1][1] = upper[1]
            stack[-1][2] += upper[2]
            stack[-1][3] += upper[3]
    return IsotonicFit(tuple((b[0], b[1], b[2] / b[3], b[3]) for b in stack))
