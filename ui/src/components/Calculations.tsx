// The two open calculations of a case file: suspicion (prior odds times named likelihood ratios)
// and the amount (a formula over cited ledger lines, with net, VAT and gross kept apart).

import { useApp } from "../app-context";
import { amountCheck, materialityCheck, suspicionCalc } from "../lib/calc";
import { KIND_LABEL, fmtAmount, fmtNum, fmtPct, humanize, label } from "../lib/format";
import type { ReplayLink } from "../lib/replay";
import type { Case } from "../types";
import { Check, RefChips, SourceCite } from "./bits";

export function SuspicionCalculation({ link }: { link: ReplayLink }) {
  const { view, goToStep } = useApp();
  const calc = suspicionCalc(link);
  const min = view.run.thresholds.accuse_min_probability;
  const p = link.posterior_probability;
  return (
    <div>
      <p className="small muted" style={{ marginBottom: 6 }}>
        Odds = prior odds × each named likelihood ratio; probability = odds / (1 + odds). The ratios are the engine's and
        are listed here so they can be challenged one by one.
      </p>
      <div className="formula" aria-label="Product of the odds">
        {calc.expression}
      </div>
      <details className="more calc-details" style={{ marginTop: 8 }}>
        <summary>Factor by factor: ratio, odds, probability and the step in the engine log</summary>
        <div className="table-wrap">
        <table className="data tight">
          <thead>
            <tr>
              <th>Factor</th>
              <th className="r">Ratio</th>
              <th className="r">Odds</th>
              <th className="r">Probability</th>
              <th>Engine log</th>
              <th>Based on</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Prior odds</td>
              <td className="r">{fmtNum(calc.prior_odds, 6)}</td>
              <td className="r">{fmtNum(calc.prior_odds, 6)}</td>
              <td className="r">{fmtPct(calc.prior_probability)}</td>
              <td className="small muted">starting value</td>
              <td className="small muted">{calc.prior_odds === null ? "no entry in person_case_links" : "prior of the link"}</td>
            </tr>
            {calc.rows.map((row, i) => (
              <tr key={i}>
                <td>{humanize(row.ratio.name)}</td>
                <td className="r">{row.ratio.ratio === null ? <span className="small">not in run file</span> : `× ${fmtNum(row.ratio.ratio, 6)}`}</td>
                <td className="r">{fmtNum(row.odds, 6)}</td>
                <td className="r">{fmtPct(row.probability)}</td>
                <td className="small">
                  {row.ratio.step === null ? (
                    <span className="muted">no event</span>
                  ) : (
                    <button type="button" className="linkish nowrap" onClick={() => goToStep(row.ratio.step!)} title={`Replay to step ${row.ratio.step}`}>
                      {fmtPct(row.ratio.from)} → {fmtPct(row.ratio.to)} · step {row.ratio.step}
                    </button>
                  )}
                </td>
                <td>
                  <RefChips ids={[...new Set([row.ratio.signal_id, row.ratio.evidence_id, ...row.ratio.refs])]} />
                </td>
              </tr>
            ))}
            <tr className="total">
              <td>Suspicion</td>
              <td className="r" />
              <td className="r">{fmtNum(calc.product_odds, 6)}</td>
              <td className="r">{fmtPct(calc.recomputed_probability)}</td>
              <td colSpan={2}>engine states {fmtPct(calc.engine_probability)}</td>
            </tr>
          </tbody>
        </table>
        </div>
      </details>
      <div style={{ display: "grid", gap: 3, marginTop: 8 }}>
        <Check ok={calc.matches}>
          {calc.matches === null
            ? "The engine's figure cannot be recomputed from the factors in the run file."
            : calc.matches
              ? `Recomputed ${fmtNum(calc.product_odds, 6)} / (1 + ${fmtNum(calc.product_odds, 6)}) = ${fmtPct(calc.recomputed_probability)}: agrees with the engine's figure.`
              : `Recomputed ${fmtPct(calc.recomputed_probability)} does not agree with the engine's ${fmtPct(calc.engine_probability)}.`}
        </Check>
        <Check ok={p === null ? null : p >= min}>
          {p === null
            ? `Accusation threshold ${fmtPct(min)}: not comparable.`
            : p >= min
              ? `${fmtPct(p)} is at or above the accusation threshold of ${fmtPct(min)}.`
              : `${fmtPct(p)} is below the accusation threshold of ${fmtPct(min)}.`}
        </Check>
      </div>
    </div>
  );
}

export function AmountFormula({ c }: { c: Case }) {
  const { view } = useApp();
  const a = c.amount;
  if (!a) {
    return <p className="small muted">The run file states no amount for this case ({label(KIND_LABEL, c.kind).toLowerCase()}).</p>;
  }
  const check = amountCheck(a);
  const m = materialityCheck(a, c.materiality_ratio, view.run.materiality);
  const materiality = view.run.materiality;
  return (
    <div>
      <p className="small muted" style={{ marginBottom: 6 }}>
        Kind: {label(KIND_LABEL, c.kind).toLowerCase()}. The amount is recomputed from the cited ledger lines; formula{" "}
        <span className="mono">{a.expression}</span>.
      </p>
      <div className="table-wrap">
        <table className="data">
          <thead>
            <tr>
              <th>Sign</th>
              <th>Ledger line</th>
              <th className="r">Amount ({a.currency})</th>
              <th>Source</th>
            </tr>
          </thead>
          <tbody>
            {a.terms.map((term, i) => (
              <tr key={i}>
                <td className="mono">{term.sign === 1 ? "+" : "−"}</td>
                <td>{term.label}</td>
                <td className="r">{fmtAmount(term.amount)}</td>
                <td style={{ minWidth: 220 }}>
                  <SourceCite source={term.source} />
                </td>
              </tr>
            ))}
            {a.terms.length === 0 && (
              <tr>
                <td colSpan={4} className="small muted">
                  The run file lists no ledger lines for this amount.
                </td>
              </tr>
            )}
            <tr className="total">
              <td>=</td>
              <td>Sum of the cited lines</td>
              <td className="r">{fmtAmount(check.sum_of_terms)}</td>
              <td />
            </tr>
          </tbody>
        </table>
      </div>
      <div className="figures">
        <div className="figure">
          <div className="label">Net</div>
          <div className="value">{fmtAmount(a.net, a.currency)}</div>
        </div>
        <div className="figure">
          <div className="label">VAT</div>
          <div className="value">{fmtAmount(a.vat, a.currency)}</div>
        </div>
        <div className="figure">
          <div className="label">Gross</div>
          <div className="value">{fmtAmount(a.gross, a.currency)}</div>
        </div>
      </div>
      <div style={{ display: "grid", gap: 3 }}>
        <Check ok={check.net_matches_terms}>
          {check.net_matches_terms
            ? "The sum of the cited lines equals the net amount."
            : `The sum of the cited lines (${fmtAmount(check.sum_of_terms)}) does not equal the net amount (${fmtAmount(a.net)}).`}
        </Check>
        <Check ok={check.gross_matches}>
          {check.gross_matches
            ? `Net + VAT = gross (${fmtAmount(a.net)} + ${fmtAmount(a.vat)} = ${fmtAmount(a.gross)}).`
            : `Net + VAT (${fmtAmount(a.net + a.vat)}) does not equal gross (${fmtAmount(a.gross)}).`}
        </Check>
      </div>
      <div className="block" style={{ marginTop: 12, paddingTop: 10 }}>
        <h4 className="sub-title">Against materiality</h4>
        {!materiality ? (
          <p className="small muted">
            The run file carries no materiality figures
            {c.materiality_ratio !== null && ` (it states a ratio of ${fmtNum(c.materiality_ratio, 4)} without them)`}.
          </p>
        ) : m.currency_mismatch ? (
          <p className="small muted">
            Materiality is stated in {materiality.currency}, the amount in {a.currency}; no ratio is shown.
          </p>
        ) : (
          <>
            <div className="formula">
              {fmtAmount(a.net)} / {fmtAmount(materiality.overall)} = {fmtNum(m.recomputed_ratio, 4)}
              {c.materiality_ratio !== null && ` (run file: ${fmtNum(c.materiality_ratio, 4)})`}
            </div>
            <div style={{ display: "grid", gap: 3, margin: "8px 0" }}>
              {c.materiality_ratio === null ? (
                <span className="small muted">The run file states no ratio for this case.</span>
              ) : (
                <Check ok={m.matches}>
                  {m.matches ? "The ratio in the run file agrees with net / overall materiality." : "The ratio in the run file does not agree with net / overall materiality."}
                </Check>
              )}
              {m.exceeds && (
                <span className="small">
                  Net amount is {m.exceeds.overall ? "at or above" : "below"} overall materiality ({fmtAmount(materiality.overall, materiality.currency)})
                  {m.exceeds.performance !== null &&
                    `, ${m.exceeds.performance ? "at or above" : "below"} performance materiality (${fmtAmount(materiality.performance!, materiality.currency)})`}
                  {m.exceeds.trivial !== null &&
                    `, ${m.exceeds.trivial ? "at or above" : "below"} the clearly-trivial threshold (${fmtAmount(materiality.trivial!, materiality.currency)})`}
                  .
                </span>
              )}
            </div>
            <SourceCite source={materiality.source} />
          </>
        )}
      </div>
    </div>
  );
}
