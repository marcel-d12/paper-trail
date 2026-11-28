// "Next request and why": the engine's proposals from `next_requests`, with the score, its
// factors, the cost and the persons each request would move. This screen proposes; it never sends
// a request.

import { useApp } from "../app-context";
import { gainCheck } from "../lib/calc";
import { fmtAmount, fmtNum, fmtPct, plural } from "../lib/format";
import { linksOfPerson, requestBudget } from "../lib/view";
import type { NextRequest } from "../types";
import { Card, Empty, PersonLink, ProofPips, RefChip, StatusBadge, Suspicion, useShowMore } from "./bits";

function gainPerCost(request: NextRequest): string {
  return request.cost > 0 ? fmtNum(request.expected_gain / request.cost, 3) : "not defined (cost 0)";
}

/** `(0.125 + 0.125) × 1`: the factors behind the score, as the run file gives them. */
function factorsText(request: NextRequest, labelled: boolean): string | null {
  const check = gainCheck(request);
  if (!check) return null;
  const weight = `${labelled ? "damage weight " : ""}${fmtNum(request.damage_weight)}`;
  if (check.formula === "expected_persons") {
    return `(${labelled ? "expected persons " : ""}${fmtNum(request.expected_persons)} + ${labelled ? "optimism bonus " : ""}${fmtNum(request.optimism_bonus ?? 0)}) × ${weight}`;
  }
  return `${labelled ? "suspicion " : ""}${fmtNum(request.probability)} × ${weight}`;
}

/**
 * The expected gain with the factors the run file gives for it. The formula is written out only
 * where it reproduces the stated score; otherwise the score stands as stated and the UI says that
 * the factors do not reproduce it.
 */
export function GainFormula({ request }: { request: NextRequest }) {
  const check = gainCheck(request);
  if (!check) return <span className="num">{fmtNum(request.expected_gain)}</span>;
  if (check.matches) {
    return (
      <span className="num">
        {fmtNum(request.expected_gain)} = {factorsText(request, true)}
      </span>
    );
  }
  return (
    <span>
      <span className="num">{fmtNum(request.expected_gain)}</span>{" "}
      <span className="small muted">
        (the factors in the run file, {factorsText(request, true)}, give {fmtNum(check.product)} and do not reproduce this score)
      </span>
    </span>
  );
}

function Tags({ request }: { request: NextRequest }) {
  return (
    <>
      {request.follow_up && (
        <span className="tag strong" title="The case already has documents and is not proven yet; such requests come first.">
          follow-up
        </span>
      )}
      {request.below_stop_line && (
        <span className="tag strong" title="Expected persons are below the engine's stop value: it would not spend a request on this.">
          below the stop line
        </span>
      )}
    </>
  );
}

/** What the engine knows about the kind of case, if the run file says so. */
function familyText(request: NextRequest): string | null {
  const parts = [
    request.family !== undefined ? `kind of case: ${request.family}` : null,
    request.family_evidence !== undefined ? `answers on this kind so far: ${request.family_evidence}` : null,
    request.answers_held !== undefined ? `answers this case already has: ${request.answers_held}` : null,
  ].filter((part): part is string => part !== null);
  return parts.length > 0 ? parts.join(" · ") : null;
}

function Moves({ request }: { request: NextRequest }) {
  const { view } = useApp();
  if (request.moves_person_ids.length === 0) return <span className="small muted">no person named</span>;
  return (
    <div style={{ display: "grid", gap: 4, minWidth: 330 }}>
      {[...new Set(request.moves_person_ids)].map((personId) => {
        const top = linksOfPerson(view, personId)[0];
        return (
          <div key={personId} className="kv-inline" style={{ color: "var(--ink)" }}>
            <PersonLink personId={personId} />
            {top ? (
              <>
                <StatusBadge status={top.status} />
                <Suspicion p={top.posterior_probability} />
                <ProofPips level={top.proof_level} compact />
              </>
            ) : (
              <span className="small muted">no finding at this step</span>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function NextRequests() {
  const { view, goToStep, goToTab } = useApp();
  const proposals = view.state.next_requests;
  const total = view.run.next_requests.length;
  const budget = requestBudget(view);
  const counted = new Set(budget.counted);
  const first = proposals[0];
  // Optional columns and tiles appear only if the run file gives the fields for at least one proposal.
  const hasSuspicion = proposals.some((p) => p.request.probability !== undefined);
  const hasAmount = proposals.some((p) => p.request.flagged_amount !== undefined);
  const hasFactors = proposals.some((p) => gainCheck(p.request) !== null);
  const hasStopLine = proposals.some((p) => p.request.below_stop_line !== undefined);
  const below = proposals.filter((p) => p.request.below_stop_line === true);
  // Sum of the expected persons the run file states for the proposals below the stop line.
  const leftUnasked = below.reduce((sum, p) => sum + (p.request.expected_persons ?? 0), 0);
  const hasExpectedPersons = below.some((p) => p.request.expected_persons !== undefined);
  const { shown, more } = useShowMore(proposals.length, "proposals");

  return (
    <div>
      <div className="view-head">
        <h2>Next request and why</h2>
        <p>
          Every transaction ID sent counts. The engine ranks what to request next by expected gain against cost; the auditor
          approves each request before it is sent. Nothing is sent from this screen.
        </p>
      </div>

      <div className="tiles">
        <div className="tile">
          <div className="label">Left under the cap</div>
          <div className="value">
            {budget.remaining} <span className="of">of {budget.cap}</span>
          </div>
          <div className="sub">
            {budget.cap} − {budget.counted.length} counted ·{" "}
            <button type="button" className="linkish" onClick={() => goToTab("ledger")}>
              request ledger
            </button>
          </div>
        </div>
        <div className="tile">
          <div className="label">Proposals at this step</div>
          <div className="value">
            {proposals.length} <span className="of">of {total} in the run file</span>
          </div>
          <div className="sub">in the engine's order</div>
        </div>
        {hasStopLine && (
          <div className="tile">
            <div className="label">Above the engine's stop line</div>
            <div className="value">
              {proposals.length - below.length} <span className="of">of {proposals.length} proposals</span>
            </div>
            <div className="sub">
              {below.length === 0
                ? "No proposal is below the stop line."
                : `${plural(below.length, "proposal")} below it: the engine would not spend a request on ${below.length === 1 ? "it" : "them"}.`}
              {below.length > 0 && hasExpectedPersons && ` Expected persons below the line add up to ${fmtNum(leftUnasked, 2)}.`}
            </div>
          </div>
        )}
      </div>

      {proposals.length === 0 ? (
        <Empty>
          {total === 0 ? (
            "The run file proposes no further request: the engine has stopped."
          ) : view.isFinal ? (
            "No proposal is visible at this step."
          ) : (
            <>
              The run file holds {plural(total, "proposal")}, recorded for the end of the run and not visible at step{" "}
              {view.state.step}.{" "}
              <button type="button" className="linkish" onClick={() => goToStep(view.state.total)}>
                Go to the last step
              </button>
            </>
          )}
        </Empty>
      ) : (
        <>
          {first && (
            <Card
              title={
                <>
                  Proposed next: <span className="mono">{first.request.transaction_id}</span>
                </>
              }
              hint="first in the engine's order"
              actions={
                <span className="chips">
                  <Tags request={first.request} />
                  <RefChip id={first.request.transaction_id} />
                </span>
              }
            >
              <div className="grid halves">
                <dl className="facts">
                  <dt>Why</dt>
                  <dd>
                    <strong>{first.request.reason}</strong>
                  </dd>
                  <dt>Expected before</dt>
                  <dd>{first.request.expected}</dd>
                  <dt>Expected gain</dt>
                  <dd>
                    <GainFormula request={first.request} />
                  </dd>
                  {first.request.probability !== undefined && (
                    <>
                      <dt>Suspicion of the case</dt>
                      <dd className="num">{fmtPct(first.request.probability)}</dd>
                    </>
                  )}
                  {first.request.flagged_amount !== undefined && (
                    <>
                      <dt>Flagged amount</dt>
                      <dd className="num">{fmtAmount(first.request.flagged_amount)} (sum of the case's flagged ledger entries)</dd>
                    </>
                  )}
                  {familyText(first.request) !== null && (
                    <>
                      <dt>Similar cases</dt>
                      <dd>{familyText(first.request)}</dd>
                    </>
                  )}
                  <dt>Cost</dt>
                  <dd className="num">
                    {fmtNum(first.request.cost)} · gain per cost {fmtNum(first.request.expected_gain)} / {fmtNum(first.request.cost)} ={" "}
                    {gainPerCost(first.request)}
                  </dd>
                </dl>
                <div>
                  <h4 className="sub-title">Would move</h4>
                  <Moves request={first.request} />
                </div>
              </div>
              {counted.has(first.request.transaction_id) && (
                <p className="check bad" style={{ marginTop: 8 }}>
                  This transaction ID is already counted in the request ledger at this step.
                </p>
              )}
            </Card>
          )}
          <Card
            title="All proposals"
            hint={
              hasFactors
                ? "as the run file states them; under each expected gain the factors it is made of; gain per cost = gain / cost"
                : "expected gain and cost as the run file states them; gain per cost = gain / cost"
            }
          >
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th className="r">#</th>
                    <th>Transaction ID</th>
                    <th>Why</th>
                    <th>Expected before</th>
                    {hasSuspicion && <th className="r">Suspicion</th>}
                    {hasAmount && <th className="r">Flagged amount</th>}
                    <th className="r">Expected gain</th>
                    <th className="r">Cost</th>
                    <th className="r">Gain per cost</th>
                    <th>Would move</th>
                  </tr>
                </thead>
                <tbody>
                  {proposals.slice(0, shown).map(({ request, index, linked }) => {
                    const check = gainCheck(request);
                    const family = familyText(request);
                    return (
                      <tr key={index}>
                        <td className="r">{index + 1}</td>
                        <td>
                          <RefChip id={request.transaction_id} />
                          {(request.follow_up || request.below_stop_line) && (
                            <div className="chips" style={{ display: "flex", marginTop: 3 }}>
                              <Tags request={request} />
                            </div>
                          )}
                          {counted.has(request.transaction_id) && <div className="small">already counted</div>}
                          {!linked && <div className="small muted">no step in the event log</div>}
                        </td>
                        <td>
                          {request.reason}
                          {family !== null && <div className="small muted">{family}</div>}
                        </td>
                        <td>{request.expected}</td>
                        {hasSuspicion && <td className="r">{request.probability === undefined ? "" : fmtPct(request.probability)}</td>}
                        {hasAmount && <td className="r">{request.flagged_amount === undefined ? "" : fmtAmount(request.flagged_amount)}</td>}
                        <td className="r">
                          {fmtNum(request.expected_gain)}
                          {check !== null && (
                            <div className="small muted">
                              {check.matches ? `= ${factorsText(request, false)}` : `factors give ${fmtNum(check.product)}`}
                            </div>
                          )}
                        </td>
                        <td className="r">{fmtNum(request.cost)}</td>
                        <td className="r">{gainPerCost(request)}</td>
                        <td>
                          <Moves request={request} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {more}
            {hasFactors && (
              <p className="small muted" style={{ marginTop: 8 }}>
                Factors under an expected gain read (expected persons + optimism bonus) × damage weight, or suspicion × damage
                weight where the run file gives only those two.
              </p>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
