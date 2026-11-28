"""Tests of the decision mathematics: closed forms where they exist, simulation where a guarantee is claimed.

Every simulation is seeded; nothing here touches a dataset, the network or the clock.
"""

import doctest
import math
import random

import pytest

from engine import inference as I


def test_doctests_in_the_module_hold():
    result = doctest.testmod(I)
    assert result.failed == 0 and result.attempted >= 40


# ---- 1. weight of evidence ------------------------------------------------------------------

def test_weights_add_where_ratios_multiply():
    ratios = [8, 3, 1.5, 2, 6, 30]
    odds = 0.05 * math.prod(ratios)
    assert I.posterior_probability(0.05, ratios) == pytest.approx(odds / (1 + odds))
    assert I.total_weight(0.05, ratios) == pytest.approx(10 * math.log10(odds))
    assert I.probability_from_decibans(I.decibans_from_probability(0.9985)) == pytest.approx(0.9985)
    assert I.decibans_from_bits(1) == pytest.approx(3.0103, abs=1e-4)
    assert I.bits_from_decibans(I.decibans_from_ratio(8)) == pytest.approx(3)
    assert I.odds_from_probability(I.probability_from_odds(7.5)) == pytest.approx(7.5)


def test_extreme_weights_do_not_overflow():
    assert I.probability_from_decibans(4000) == 1.0
    assert I.probability_from_decibans(-4000) == 0.0
    assert I.probability_from_decibans(math.inf) == 1.0
    assert I.decibans_from_ratio(0) == -math.inf
    assert I.odds_from_probability(1.0) == math.inf and I.probability_from_odds(math.inf) == 1.0
    with pytest.raises(ValueError):
        I.odds_from_probability(1.2)
    with pytest.raises(ValueError):
        I.decibans_from_ratio(-1)


def test_dependent_signals_interpolate_between_one_observation_and_independence():
    weights = [("payee", 9.0), ("payee", 4.8), ("payee", -2.0), ("approval", 3.0), (None, 1.8)]
    assert I.combine_dependent(weights, rho=1.0) == pytest.approx(9.0 + 4.8 - 2.0 + 3.0 + 1.8)
    assert I.combine_dependent(weights, rho=0.0) == pytest.approx(9.0 + 3.0 + 1.8)
    assert I.shrink_dependent(weights, rho=0.5) == [9.0, 2.4, -1.0, 3.0, 1.8]
    positive = [("g", 5.0), ("g", 4.0), ("g", 3.0)]
    totals = [I.combine_dependent(positive, rho=r / 10) for r in range(11)]
    assert totals == sorted(totals) and totals[0] == 5.0 and totals[-1] == 12.0
    # the strongest signal of a group is the one with the largest absolute weight, also when it exonerates
    assert I.shrink_dependent([("g", 2.0), ("g", -7.0)], rho=0.0) == [0.0, -7.0]
    with pytest.raises(ValueError):
        I.combine_dependent(weights, rho=1.5)


# ---- 2. sequential decisions ----------------------------------------------------------------

def test_wald_bounds_and_decisions():
    upper, lower = I.sprt_bounds(0.01, 0.2)
    assert upper == pytest.approx(math.log(80)) and lower == pytest.approx(math.log(0.2 / 0.99))
    db_upper, db_lower = I.sprt_bounds_decibans(0.01, 0.2)
    assert db_upper == pytest.approx(I.decibans_from_ratio(80)) and db_lower == pytest.approx(I.decibans_from_ratio(0.2 / 0.99))
    assert I.sprt_decision(upper, 0.01, 0.2) == I.ACCUSE
    assert I.sprt_decision(lower, 0.01, 0.2) == I.CLEAR
    assert I.sprt_decision((upper + lower) / 2, 0.01, 0.2) == I.CONTINUE
    assert I.ville_threshold(0.01) == pytest.approx(100.0)
    assert I.anytime_valid_p_value(0.3) == 1.0 and I.anytime_valid_p_value(400) == pytest.approx(0.0025)
    for bad in ((0.0, 0.2), (0.6, 0.5), (0.1, 1.0)):
        with pytest.raises(ValueError):
            I.sprt_bounds(*bad)


def test_ville_bound_holds_when_documents_and_stopping_are_chosen_adaptively():
    """An innocent person: the evidence is a product of likelihood ratios of whatever document the
    investigator picks next, and the investigator stops the moment the threshold is reached. The share of
    runs that ever reach 1/alpha must stay below alpha."""
    rng = random.Random(7)
    alpha, runs, horizon = 0.05, 4000, 300
    reached = 0
    for _ in range(runs):
        evidence = 1.0
        for _step in range(horizon):
            # the choice of the next document depends on what was seen so far
            p_innocent, p_guilty = (0.1, 0.5) if evidence < 3 else (0.3, 0.6)
            hit = rng.random() < p_innocent
            evidence *= (p_guilty / p_innocent) if hit else ((1 - p_guilty) / (1 - p_innocent))
            if I.anytime_valid_decision(evidence, alpha):
                reached += 1
                break
    assert reached / runs <= alpha
    assert reached > 0  # the bound is not trivially met: some innocent runs do get there


def test_wald_sample_size_and_error_rates_match_a_simulation():
    rng = random.Random(11)
    alpha, beta, p0, p1 = 0.05, 0.10, 0.3, 0.5
    info_guilty = p1 * math.log(p1 / p0) + (1 - p1) * math.log((1 - p1) / (1 - p0))
    info_innocent = p0 * math.log(p0 / p1) + (1 - p0) * math.log((1 - p0) / (1 - p1))
    predicted = I.expected_documents(alpha, beta, info_guilty, info_innocent)

    def run(p_true: float) -> tuple[str, int]:
        log_ratio, n = 0.0, 0
        while True:
            n += 1
            hit = rng.random() < p_true
            log_ratio += math.log(p1 / p0) if hit else math.log((1 - p1) / (1 - p0))
            decision = I.sprt_decision(log_ratio, alpha, beta)
            if decision != I.CONTINUE:
                return decision, n

    guilty = [run(p1) for _ in range(3000)]
    innocent = [run(p0) for _ in range(3000)]
    mean_guilty = sum(n for _, n in guilty) / len(guilty)
    mean_innocent = sum(n for _, n in innocent) / len(innocent)
    # Wald ignores the overshoot over the bound, so the real test needs a little more than predicted
    assert predicted["if_guilty"] * 0.95 <= mean_guilty <= predicted["if_guilty"] * 1.3
    assert predicted["if_innocent"] * 0.95 <= mean_innocent <= predicted["if_innocent"] * 1.3
    assert sum(1 for d, _ in innocent if d == I.ACCUSE) / len(innocent) <= alpha
    assert sum(1 for d, _ in guilty if d == I.CLEAR) / len(guilty) <= beta
    assert I.minimum_documents(alpha, info_guilty) == pytest.approx(math.log(1 / alpha) / info_guilty)
    assert I.mean_information([math.e, math.e ** 3]) == pytest.approx(2.0)


def test_binary_divergence_is_zero_only_for_equal_coins():
    assert I.binary_divergence(0.3, 0.3) == pytest.approx(0.0)
    assert I.binary_divergence(0.3, 0.6) > 0 and I.binary_divergence(0.0, 0.6) == pytest.approx(-math.log(0.4))
    with pytest.raises(ValueError):
        I.expected_documents(0.01, 0.2, 0.0)


# ---- 3. from a p-value to evidence ----------------------------------------------------------

def test_binomial_tail_agrees_with_direct_enumeration():
    for k, n, p0 in ((0, 10, 0.3), (3, 10, 0.3), (9, 27, 0.03), (73, 103, 0.12), (10, 10, 0.5), (11, 10, 0.5)):
        direct = sum(math.comb(n, i) * p0 ** i * (1 - p0) ** (n - i) for i in range(max(k, 0), n + 1))
        assert I.binomial_tail(k, n, p0) == pytest.approx(direct, rel=1e-9, abs=1e-300)
    assert I.binomial_tail(1, 5, 0.0) == 0.0 and I.binomial_tail(5, 5, 1.0) == 1.0


@pytest.mark.parametrize("calibrator", [lambda p: I.p_to_e(p, 0.5), lambda p: I.p_to_e(p, 0.15),
                                        lambda p: I.p_to_e(p, 0.9), I.p_to_e_integrated])
def test_calibrated_tail_probabilities_are_valid_e_values_under_the_null(calibrator):
    """Exact, no simulation: under the null the expectation of the e-value is at most 1."""
    for n, p0 in ((30, 0.1), (27, 0.03), (103, 0.12), (5, 0.5)):
        pmf = [math.comb(n, x) * p0 ** x * (1 - p0) ** (n - x) for x in range(n + 1)]
        expectation = sum(pmf[x] * calibrator(I.binomial_tail(x, n, p0)) for x in range(n + 1))
        assert expectation <= 1.0 + 1e-9


def test_integrated_calibrator_is_the_average_over_kappa():
    steps = 20000
    for p in (1e-8, 1e-4, 0.01, 0.2, 0.9):
        numeric = sum(I.p_to_e(p, (i + 0.5) / steps) for i in range(steps)) / steps
        assert numeric == pytest.approx(I.p_to_e_integrated(p), rel=1e-4)
    values = [I.p_to_e_integrated(10 ** -k) for k in range(0, 12)]
    assert values == sorted(values)  # smaller p, more evidence
    assert I.p_to_e_integrated(0.0) == math.inf and I.p_to_e(0.0) == math.inf
    assert I.p_to_e_integrated(1 - 1e-9) == pytest.approx(0.5, abs=1e-6)


def test_sellke_bound_is_the_supremum_over_the_calibrators():
    for p in (1e-6, 1e-3, 0.05, 0.3):
        best = max(I.p_to_e(p, k / 2000) for k in range(1, 2000))
        assert best <= I.sellke_bound(p) * (1 + 1e-9)
        assert best == pytest.approx(I.sellke_bound(p), rel=1e-3)
        assert I.p_to_e_integrated(p) <= I.sellke_bound(p)
    assert I.sellke_bound(0.5) == 1.0 and I.sellke_bound(0.0) == math.inf


def test_dependent_e_values_may_be_averaged_but_not_multiplied():
    """Two copies of one e-value: their mean keeps expectation 1 under the null, their product does not."""
    grid = 200000
    mean_expectation = product_expectation = 0.0
    for i in range(grid):
        p = (i + 0.5) / grid
        e = I.p_to_e(p, 0.8)
        mean_expectation += I.merge_e_values_dependent([e, e]) / grid
        product_expectation += I.merge_e_values_independent([e, e]) / grid
    assert mean_expectation == pytest.approx(1.0, abs=5e-3)
    assert product_expectation > 1.05  # kappa^2 / (2 kappa - 1) = 1.0667 for kappa = 0.8
    with pytest.raises(ValueError):
        I.merge_e_values_dependent([])


def test_confidence_bounds_for_a_proportion_are_exact_and_cover():
    # by definition of the exact bounds: at the lower bound k or more hits have probability delta, at the upper k or fewer
    for k, n in ((3, 20), (9, 10), (17, 40), (1, 200)):
        low, high = I.proportion_lower_bound(k, n), I.proportion_upper_bound(k, n)
        assert low < k / n < high
        assert I.binomial_tail(k, n, low) == pytest.approx(0.05, rel=1e-6)
        assert 1 - I.binomial_tail(k + 1, n, high) == pytest.approx(0.05, rel=1e-6)
    assert I.proportion_lower_bound(0, 25) == 0.0 and I.proportion_upper_bound(25, 25) == 1.0
    # "rule of three": nothing seen in n trials bounds the rate by about 3 / n
    for n in (30, 100, 300):
        assert I.proportion_upper_bound(0, n) == pytest.approx(1 - 0.05 ** (1 / n), rel=1e-9)
        assert I.proportion_upper_bound(0, n) == pytest.approx(3 / n, rel=0.06)
    # coverage: over repeated samples the lower bound lies above the truth in at most delta of them
    rng = random.Random(23)
    truth, n, repetitions = 0.3, 40, 3000
    bound_for = {k: I.proportion_lower_bound(k, n) for k in range(n + 1)}
    too_high = sum(1 for _ in range(repetitions) if bound_for[sum(rng.random() < truth for _ in range(n))] > truth)
    assert 0 < too_high / repetitions <= 0.05
    with pytest.raises(ValueError):
        I.proportion_upper_bound(5, 3)


def test_a_counted_likelihood_ratio_is_only_as_large_as_the_innocent_cases_allow():
    low, high = I.likelihood_ratio_bounds(9, 10, 0, 40)
    assert low == pytest.approx(I.proportion_lower_bound(9, 10) / I.proportion_upper_bound(0, 40)) and high == math.inf
    assert 8 < low < 9
    # the same fact never seen among 400 innocent cases supports a ratio ten times larger
    assert I.likelihood_ratio_bounds(9, 10, 0, 400)[0] == pytest.approx(10 * low, rel=0.05)
    # an exonerating fact: common among innocent cases, rare among guilty ones
    low, high = I.likelihood_ratio_bounds(1, 20, 30, 40)
    assert low < high < 1
    # the point estimate lies between the bounds
    low, high = I.likelihood_ratio_bounds(12, 20, 4, 50)
    assert low < (12 / 20) / (4 / 50) < high


# ---- 4. many candidates at once -------------------------------------------------------------

def test_e_bh_follows_its_definition_and_counts_candidates_without_evidence():
    evidence = [200, 60, 30, 1, 0.5]
    assert I.e_bh(evidence, 0.1).selected == (0, 1, 2)
    assert I.e_bh(evidence, 0.1, m=350).count == 0            # among 350 employees, 200 is not enough
    strong = I.e_bh([2500, 13000, 4000, 2.0], 0.1, m=350)
    assert strong.selected == (0, 1, 2) and strong.threshold == pytest.approx(350 / (0.1 * 3))
    assert I.e_bh([], 0.1).count == 0
    assert I.e_bh([5.0, 5.0], 0.5).selected == (0, 1)          # ties are kept together when both pass
    with pytest.raises(ValueError):
        I.e_bh([1.0, 2.0], 0.1, m=1)


def test_e_bh_controls_false_discoveries_even_when_all_innocent_candidates_move_together():
    rng = random.Random(3)
    alpha, innocent, guilty, repetitions = 0.1, 40, 10, 3000
    share_false = 0.0
    for _ in range(repetitions):
        shared = I.p_to_e(rng.random(), 0.5)  # one p-value for all innocent candidates: perfect dependence
        evidence = [shared] * innocent + [I.p_to_e(10 ** rng.uniform(-8, -3), 0.5) for _ in range(guilty)]
        chosen = I.e_bh(evidence, alpha)
        share_false += sum(1 for i in chosen.selected if i < innocent) / max(1, chosen.count)
    assert share_false / repetitions <= alpha * innocent / (innocent + guilty)


def test_benjamini_hochberg_controls_false_discoveries_for_independent_tests():
    rng = random.Random(4)
    alpha, nulls, signals, repetitions = 0.1, 40, 10, 2000
    share_false = 0.0
    for _ in range(repetitions):
        p_values = [rng.random() for _ in range(nulls)] + [10 ** rng.uniform(-8, -3) for _ in range(signals)]
        chosen = I.benjamini_hochberg(p_values, alpha)
        share_false += sum(1 for i in chosen.selected if i < nulls) / max(1, chosen.count)
    assert share_false / repetitions <= alpha * nulls / (nulls + signals) + 0.01
    assert I.benjamini_hochberg([0.5, 0.9], 0.05).count == 0


def test_false_discovery_rates_separate_a_planted_group_from_the_null():
    rng = random.Random(5)
    z_scores = [rng.gauss(0, 1) for _ in range(900)] + [rng.gauss(4, 1) for _ in range(100)]
    p_values = [I.p_from_z(z) for z in z_scores]
    assert 0.85 <= I.estimate_null_proportion(p_values) <= 1.0
    local = I.local_fdr(z_scores)
    ordinary = [f for z, f in zip(z_scores, local) if 0 < z < 1.5]
    extreme = [f for z, f in zip(z_scores, local) if z > 4.0]
    assert sum(ordinary) / len(ordinary) > 0.85
    assert sum(extreme) / len(extreme) < 0.1
    assert all(f == 1.0 for z, f in zip(z_scores, local) if z <= 0)
    tail = I.q_values(p_values)
    by_p = [q for _, q in sorted(zip(p_values, tail))]
    assert by_p == sorted(by_p) and by_p[0] < 0.01 and by_p[-1] <= 1.0
    assert I.z_from_p(I.p_from_z(2.5)) == pytest.approx(2.5, abs=1e-6)
    assert I.local_fdr([]) == [] and I.q_values([]) == []


# ---- 5. learning across cases of one kind ---------------------------------------------------

def test_beta_family_updates_and_tells_the_siblings():
    family = I.BetaFamily.from_mean(0.23, 4.0)
    assert family.mean == pytest.approx(0.23) and family.a + family.b == pytest.approx(4.0)
    confirmed = family.update(confirmed=1)
    cleared = family.update(cleared=1)
    assert confirmed.mean == pytest.approx((0.92 + 1) / 5) and cleared.mean == pytest.approx(0.92 / 5)
    assert family.sibling_ratio(confirmed=1) == pytest.approx(confirmed.odds / family.odds) and family.sibling_ratio(confirmed=1) > 1
    assert family.sibling_ratio(cleared=1) < 1 and family.sibling_ratio() == pytest.approx(1.0)
    # the expected posterior mean equals the prior mean: learning does not move the belief on average
    assert family.mean * confirmed.mean + (1 - family.mean) * cleared.mean == pytest.approx(family.mean)
    assert family.probability(odds_modifier=2.0) == pytest.approx(I.probability_from_odds(2 * family.odds))
    assert family.variance == pytest.approx(0.23 * 0.77 / 5.0)
    with pytest.raises(ValueError):
        I.BetaFamily(0.0, 1.0)


def test_thompson_samples_follow_the_belief_and_are_reproducible():
    family = I.BetaFamily(3.0, 9.0)
    draws = [family.thompson_sample(random.Random(seed)) for seed in range(3000)]
    assert sum(draws) / len(draws) == pytest.approx(family.mean, abs=0.02)
    assert family.thompson_sample(random.Random(42)) == family.thompson_sample(random.Random(42))
    assert all(0.0 <= d <= 1.0 for d in draws)


def test_information_has_value_only_if_an_outcome_could_change_the_next_step():
    vague = {"payee": I.BetaFamily.from_mean(0.2, 2.0)}
    firm = {"payee": I.BetaFamily.from_mean(0.2, 200.0)}
    cases = [I.OpenCase("payee") for _ in range(4)]
    # at a unit cost of 0.3 the siblings are not worth asking today; a confirmation would make them so
    assert I.knowledge_gradient(0, cases, vague, unit_cost=0.3)["learning"] > 0
    # with a firm belief one more answer changes nothing
    assert I.knowledge_gradient(0, cases, firm, unit_cost=0.3)["learning"] == pytest.approx(0.0)
    # if the siblings are asked whatever happens, the answer cannot change the plan either
    assert I.knowledge_gradient(0, cases, vague, unit_cost=0.01)["learning"] == pytest.approx(0.0, abs=1e-12)
    # no sibling, nothing to learn for later; another family is untouched by the answer
    assert I.knowledge_gradient(0, cases[:1], vague, unit_cost=0.3)["learning"] == 0.0
    mixed_cases = [I.OpenCase("payee"), I.OpenCase("claims")]
    mixed = {"payee": I.BetaFamily.from_mean(0.2, 2.0), "claims": I.BetaFamily.from_mean(0.2, 2.0)}
    assert I.knowledge_gradient(0, mixed_cases, mixed, unit_cost=0.3)["learning"] == 0.0
    gradient = I.knowledge_gradient(0, cases, vague, unit_cost=0.3)
    assert gradient["total"] == pytest.approx(gradient["immediate"] + gradient["learning"])
    assert gradient["immediate"] == pytest.approx(0.2 - 0.3)
    with pytest.raises(IndexError):
        I.knowledge_gradient(9, cases, vague)
    with pytest.raises(ValueError):
        I.knowledge_gradient(0, cases, vague, horizon="forever")


def test_one_answer_about_a_large_family_is_worth_more_than_about_a_small_one():
    family = {"payee": I.BetaFamily.from_mean(0.23, 4.0)}
    small = [I.OpenCase("payee") for _ in range(2)]
    large = [I.OpenCase("payee") for _ in range(16)]
    # the classical gradient looks one request ahead and so cannot tell the two apart
    assert I.knowledge_gradient(0, small, family, 0.25)["learning"] == pytest.approx(I.knowledge_gradient(0, large, family, 0.25)["learning"])
    # counting every sibling the answer would make worth a unit, fifteen siblings weigh fifteen times one
    one = I.knowledge_gradient(0, small, family, 0.25, horizon="all")["learning"]
    fifteen = I.knowledge_gradient(0, large, family, 0.25, horizon="all")["learning"]
    assert one > 0 and fifteen == pytest.approx(15 * one)
    # the request does not pay by itself, and pays through what it teaches
    gradient = I.knowledge_gradient(0, large, family, 0.25, horizon="all")
    assert gradient["immediate"] < 0 < gradient["total"]


def test_knowledge_gradient_of_a_typical_member_is_never_negative():
    rng = random.Random(9)
    for _ in range(300):
        family = I.BetaFamily.from_mean(rng.uniform(0.02, 0.9), rng.uniform(0.5, 20))
        cases = [I.OpenCase("f", value=rng.uniform(0.5, 3), resolution=rng.uniform(0.2, 1)) for _ in range(rng.randint(1, 6))]
        cost = rng.uniform(0, 1)
        for horizon in ("next", "all"):
            assert I.knowledge_gradient(0, cases, {"f": family}, unit_cost=cost, horizon=horizon)["learning"] >= -1e-12


# ---- 6. choosing the next request -----------------------------------------------------------

def test_entropy_and_information_gain():
    assert I.binary_entropy(0.5) == 1.0 and I.binary_entropy(0.0) == 0.0
    assert I.binary_entropy(0.2) == pytest.approx(I.binary_entropy(0.8)) == pytest.approx(0.7219, abs=1e-4)
    assert I.expected_information_gain(0.2, 0.5) == pytest.approx(0.5 * I.binary_entropy(0.2))
    assert I.expected_information_gain(0.5) > I.expected_information_gain(0.95)
    vague, firm = I.BetaFamily.from_mean(0.2, 2.0), I.BetaFamily.from_mean(0.2, 2000.0)
    assert I.family_information_gain(vague, siblings=15) > 10 * I.family_information_gain(firm, siblings=15) >= 0
    assert I.family_information_gain(vague, siblings=0) == 0.0
    assert I.family_information_gain(vague, siblings=15, resolution=0.5) == pytest.approx(0.5 * I.family_information_gain(vague, siblings=15))


def test_the_accusation_threshold_follows_from_the_loss():
    assert I.accusation_threshold(3.0, 1.0) == 0.75
    assert I.accusation_threshold(1.0, 1.0) == 0.5
    assert I.accusation_threshold(0.0, 1.0) == 0.0
    threshold = I.accusation_threshold(9.0, 1.0)
    assert I.action_value(threshold - 0.01, 1.0, 9.0) == 0.0
    assert I.action_value(threshold, 1.0, 9.0) == pytest.approx(0.0, abs=1e-9)
    assert I.action_value(threshold + 0.01, 1.0, 9.0) > 0.0


def test_value_of_information_is_never_negative_and_matches_its_closed_form():
    rng = random.Random(13)
    for _ in range(500):
        p, r = rng.random(), rng.random()
        value, cost = rng.uniform(0.5, 2), rng.uniform(0.5, 9)
        general = I.evsi(p, [(r * p, 1.0), (r * (1 - p), 0.0), (1 - r, p)], value, cost)
        assert general >= 0
        assert general == pytest.approx(I.evsi_resolving(p, r, value, cost, accuse_without_document=True), abs=1e-9)
        assert I.evsi_resolving(p, r, value, cost) == pytest.approx(r * p * value)
    # a document that cannot move the posterior is worth nothing
    assert I.evsi(0.4, [(1.0, 0.4)], 1.0, 3.0) == 0.0
    # above the threshold a settling document is worth exactly the false accusations it prevents
    assert I.evsi_resolving(0.9, 1.0, 1.0, 3.0, accuse_without_document=True) == pytest.approx(0.1 * 3.0)
    with pytest.raises(ValueError):
        I.evsi(0.4, [(0.5, 0.4)])
    assert I.should_stop(0.12, 0.15) and not I.should_stop(0.15, 0.15)


# ---- 7. calibration -------------------------------------------------------------------------

def test_scores_of_perfect_and_of_uninformative_forecasts():
    assert I.brier_score([1.0, 0.0, 1.0], [1, 0, 1]) == 0.0
    assert I.brier_score([0.5, 0.5], [1, 0]) == 0.25
    assert I.log_loss([0.5, 0.5], [1, 0]) == pytest.approx(math.log(2))
    assert I.log_loss([1.0], [0]) == pytest.approx(-math.log(1e-12))   # a confident error is clipped, not infinite
    with pytest.raises(ValueError):
        I.brier_score([0.5], [2])
    with pytest.raises(ValueError):
        I.brier_score([], [])


def test_calibration_error_tells_honest_forecasts_from_overconfident_ones():
    rng = random.Random(17)
    forecasts = [rng.random() for _ in range(6000)]
    honest = [1 if rng.random() < p else 0 for p in forecasts]
    overconfident = [1 if rng.random() < p * p else 0 for p in forecasts]  # the truth is p squared
    assert I.expected_calibration_error(forecasts, honest) < 0.03
    assert I.expected_calibration_error(forecasts, overconfident) > 0.12
    bins = I.reliability_bins(forecasts, honest, bins=5)
    assert sum(b["count"] for b in bins) == 6000 and all(abs(b["mean_forecast"] - b["observed"]) < 0.05 for b in bins)
    assert I.reliability_bins([1.0], [1], bins=4)[0]["low"] == 0.75   # a forecast of exactly 1 falls in the last bin


def test_isotonic_regression_is_monotone_keeps_the_mean_and_recalibrates():
    rng = random.Random(19)
    xs = [rng.random() for _ in range(3000)]
    ys = [1 if rng.random() < x * x else 0 for x in xs]
    fit = I.isotonic_regression(xs, ys)
    values = [block[2] for block in fit.blocks]
    assert values == sorted(values)
    assert sum(block[2] * block[3] for block in fit.blocks) == pytest.approx(sum(ys))
    recalibrated = [fit.predict(x) for x in xs]
    assert I.brier_score(recalibrated, ys) < I.brier_score(xs, ys)
    assert I.expected_calibration_error(recalibrated, ys) < 0.02
    grid = [fit.predict(i / 100) for i in range(101)]
    assert grid == sorted(grid)                      # also between and outside the fitted points
    assert fit.predict(-1.0) == values[0] and fit.predict(2.0) == values[-1]


def _tiny_company(folder, name, guilty_person, stated):
    """A made-up company folder in the layout the calibration script reads: truth, staff list, one run file."""
    import json

    root = folder / name
    (root / "sim" / "ours").mkdir(parents=True)
    (root / "records" / "company").mkdir(parents=True)
    (root / "records" / "company" / "staff-directory.csv").write_text(
        "Record,Staff directory\nSource,Example Co\n\nPerson ID,Employee no,Name\nP-1,1,Alpha\nP-2,2,Beta\nP-3,3,Gamma\n", encoding="utf-8")
    (root / "truth.json").write_text(json.dumps({"guilty": [{"person_id": guilty_person, "entries": ["TX-1"]}]}), encoding="utf-8")
    links = [{"person_id": person, "case_id": case, "proof_level": level, "status": status,
              "suspicion": {"posterior_probability": p, "likelihood_ratios": [{"name": "r", "ratio": ratio}]}}
             for person, case, p, level, status, ratio in stated]
    run = {"thresholds": {"accuse_min_probability": 0.9},
           "signals": [{"case_id": "C-1", "sources": [{"transaction_id": "TX-1"}]}, {"case_id": "C-2", "sources": [{"transaction_id": "TX-9"}]}],
           "evidence": [{"case_id": "C-2", "source": {"transaction_id": "TX-8"}}],
           "person_case_links": links}
    (root / "sim" / "ours" / "run.json").write_text(json.dumps(run), encoding="utf-8")
    return root


def test_calibration_script_labels_links_by_the_organisers_rule(tmp_path, capsys):
    from evaluation import calibration

    first = _tiny_company(tmp_path, "synth-1", "P-1", [("P-1", "C-1", 0.95, 4, "ready_to_accuse", 6000.0),
                                                       ("P-1", "C-2", 0.30, 0, "candidate", 4.0),
                                                       ("P-2", "C-1", 0.10, 2, "candidate", 2.0),
                                                       ("P-3", "C-2", 0.05, 0, "cleared", 0.5)])
    _tiny_company(tmp_path, "synth-2", "P-2", [("P-2", "C-1", 0.60, 3, "candidate", 30.0), ("P-1", "C-1", 0.10, 0, "candidate", 2.0)])
    records = calibration.collect(first, "ours")
    by_key = {(r["person_id"], r["case_id"]): r for r in records}
    assert by_key[("P-1", "C-1")]["responsible_for_this_case"] == 1          # responsible, and the case holds their entry
    assert by_key[("P-1", "C-2")]["responsible_for_this_case"] == 0          # responsible, but for another case
    assert by_key[("P-1", "C-2")]["responsible_at_all"] == 1
    assert by_key[("P-2", "C-1")]["responsible_for_this_case"] == 0          # on the case, not responsible
    assert by_key[("P-1", "C-1")]["evidence"] == 6000.0
    assert calibration.staff_count(first) == 3

    assert calibration.main(["--data", str(tmp_path), "--json", str(tmp_path / "report.json")]) == 0
    text = capsys.readouterr().out
    assert "6 person-case links from 2 companies" in text and "leave one company out" in text
    import json

    report = json.loads((tmp_path / "report.json").read_text())
    assert report["responsible_for_this_case"]["stated"]["came_true"] == 2
    assert report["by_proof_level"][0] == {"proof_level": 0, "links": 3, "responsible_for_this_case": 0, "mean_stated": 0.15}
    # among three staff, evidence of 6000 passes e-BH at alpha 0.1 (needs 3 / 0.1 = 30), evidence of 4 does not
    assert report["what_if_e_bh"]["per_dataset"][0]["selected"] == 1 and report["what_if_e_bh"]["per_dataset"][0]["responsible"] == 1


def test_calibration_script_says_so_when_there_is_nothing_to_read(tmp_path, capsys):
    from evaluation import calibration

    assert calibration.main(["--data", str(tmp_path)]) == 2
    assert "Run the benchmark first" in capsys.readouterr().err


def test_isotonic_regression_on_small_cases():
    assert [b[2] for b in I.isotonic_regression([1, 2, 3], [0.1, 0.5, 0.9]).blocks] == [0.1, 0.5, 0.9]   # already monotone
    assert [b[2] for b in I.isotonic_regression([1, 2, 3], [3.0, 2.0, 1.0]).blocks] == [2.0]             # one pooled block
    tied = I.isotonic_regression([0.3, 0.3, 0.7], [1, 0, 1])
    assert tied.predict(0.3) == 0.5 and tied.predict(0.7) == 1.0 and tied.predict(0.5) == pytest.approx(0.75)
    weighted = I.isotonic_regression([1, 2], [1.0, 0.0], weights=[3.0, 1.0])
    assert weighted.blocks[0][2] == pytest.approx(0.75)
    refit = I.isotonic_regression([b[0] for b in tied.blocks], [b[2] for b in tied.blocks])
    assert [b[2] for b in refit.blocks] == [b[2] for b in tied.blocks]                                   # idempotent
    with pytest.raises(ValueError):
        I.isotonic_regression([1, 2], [1.0])
