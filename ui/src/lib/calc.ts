// The open calculations, laid out step by step so the UI and the report can show them.
// The figures that count (posterior, net, VAT, gross) are the run file's; what is computed here is
// only the arithmetic an auditor would redo by hand to check them, and each result is compared
// with the run file's figure instead of replacing it.

import type { Amount, Materiality, NextRequest } from "../types";
import { fmtNum } from "./format";
import { PROBABILITY_TOLERANCE, type ReplayLink, type ReplayRatio } from "./replay";

export interface SuspicionRow {
  ratio: ReplayRatio;
  /** Prior odds times all ratios up to and including this one; null once a ratio is unknown. */
  odds: number | null;
  /** odds / (1 + odds). */
  probability: number | null;
}

export interface SuspicionCalc {
  prior_odds: number | null;
  prior_probability: number | null;
  rows: SuspicionRow[];
  /** Prior odds times all applied ratios. */
  product_odds: number | null;
  recomputed_probability: number | null;
  /** The engine's figure: the `to` of the last probability_changed event (or the prior). */
  engine_probability: number | null;
  /** Whether the recomputed value equals the engine's within rounding; null if it cannot be recomputed. */
  matches: boolean | null;
  /** `0.05 × 20 × 10 = 10` */
  expression: string;
}

export function suspicionCalc(link: ReplayLink): SuspicionCalc {
  let odds: number | null = link.prior_odds;
  const rows: SuspicionRow[] = link.ratios.map((ratio) => {
    odds = odds === null || ratio.ratio === null ? null : odds * ratio.ratio;
    return { ratio, odds, probability: odds === null ? null : odds / (1 + odds) };
  });
  const recomputed = odds === null ? null : odds / (1 + odds);
  const engine = link.posterior_probability;
  const factors = [
    link.prior_odds === null ? "unknown prior odds" : fmtNum(link.prior_odds, 6),
    ...link.ratios.map((r) => (r.ratio === null ? "unknown ratio" : fmtNum(r.ratio, 6))),
  ];
  return {
    prior_odds: link.prior_odds,
    prior_probability: link.prior_probability,
    rows,
    product_odds: odds,
    recomputed_probability: recomputed,
    engine_probability: engine,
    matches: recomputed === null || engine === null ? null : Math.abs(recomputed - engine) <= PROBABILITY_TOLERANCE,
    expression: `${factors.join(" × ")} = ${odds === null ? "not computable" : fmtNum(odds, 6)}`,
  };
}

export interface GainCheck {
  /** Which of the contract's two formulas the run file gives the factors for. */
  formula: "expected_persons" | "probability";
  /** (expected_persons + optimism_bonus) × damage_weight, or probability × damage_weight, recomputed. */
  product: number;
  /** Whether it equals the run file's expected_gain within rounding. */
  matches: boolean;
}

/** Null if the run file does not give the factors of the expected gain. */
export function gainCheck(request: NextRequest): GainCheck | null {
  const weight = request.damage_weight;
  if (weight === undefined) return null;
  if (request.expected_persons !== undefined) {
    const product = (request.expected_persons + (request.optimism_bonus ?? 0)) * weight;
    return { formula: "expected_persons", product, matches: Math.abs(product - request.expected_gain) <= 0.005 };
  }
  if (request.probability !== undefined) {
    const product = request.probability * weight;
    return { formula: "probability", product, matches: Math.abs(product - request.expected_gain) <= 0.005 };
  }
  return null;
}

/** Half a cent: amounts are compared the way the contract's own test compares them. */
export const AMOUNT_TOLERANCE = 0.005;

export interface AmountCheck {
  /** Sum of sign × amount over the cited ledger lines. */
  sum_of_terms: number;
  net_matches_terms: boolean;
  /** net + vat = gross. */
  gross_matches: boolean;
  /** `+ 12,000.00 − 2,000.00` built from the terms. */
  term_count: number;
}

export function amountCheck(amount: Amount): AmountCheck {
  const sum = amount.terms.reduce((total, term) => total + term.sign * term.amount, 0);
  return {
    sum_of_terms: sum,
    net_matches_terms: Math.abs(sum - amount.net) < AMOUNT_TOLERANCE,
    gross_matches: Math.abs(amount.net + amount.vat - amount.gross) < AMOUNT_TOLERANCE,
    term_count: amount.terms.length,
  };
}

export interface MaterialityCheck {
  /** net / overall materiality, recomputed. Null without a materiality figure in the same currency. */
  recomputed_ratio: number | null;
  stated_ratio: number | null;
  matches: boolean | null;
  /** Which of the planning document's thresholds the net amount exceeds. */
  exceeds: { overall: boolean; performance: boolean | null; trivial: boolean | null } | null;
  currency_mismatch: boolean;
}

export function materialityCheck(
  amount: Amount,
  statedRatio: number | null,
  materiality: Materiality | null,
): MaterialityCheck {
  if (!materiality) {
    return { recomputed_ratio: null, stated_ratio: statedRatio, matches: null, exceeds: null, currency_mismatch: false };
  }
  if (materiality.currency !== amount.currency) {
    return { recomputed_ratio: null, stated_ratio: statedRatio, matches: null, exceeds: null, currency_mismatch: true };
  }
  const net = Math.abs(amount.net);
  const ratio = materiality.overall === 0 ? null : amount.net / materiality.overall;
  return {
    recomputed_ratio: ratio,
    stated_ratio: statedRatio,
    matches: ratio === null || statedRatio === null ? null : Math.abs(ratio - statedRatio) <= 1e-3,
    exceeds: {
      overall: net >= materiality.overall,
      performance: materiality.performance === null ? null : net >= materiality.performance,
      trivial: materiality.trivial === null ? null : net >= materiality.trivial,
    },
    currency_mismatch: false,
  };
}
