// "Next request and why": the engine's proposals from `next_requests`, with expected gain, cost
// and the persons each request would move. This screen proposes; it never sends a request.

import { useApp } from "../app-context";
import { gainCheck } from "../lib/calc";
import { fmtAmount, fmtNum, fmtPct, plural } from "../lib/format";
import { linksOfPerson, requestBudget } from "../lib/view";
import type { NextRequest } from "../types";
import { Card, Check, Empty, PersonLink, ProofPips, RefChip, StatusBadge, Suspicion } from "./bits";

function gainPerCost(request: NextRequest): string {
  return request.cost > 0 ? fmtNum(request.expected_gain / request.cost, 3) : "not defined (cost 0)";
}

/** The expected gain as the product the run file says it is, where it gives both factors. */
export function GainFormula({ request }: { request: NextRequest }) {
  const check = gainCheck(request);
  if (!check) return <span className="num">{fmtNum(request.expected_gain)}</span>;
  return (
    <span>
      <span className="num">
        {fmtNum(request.expected_gain)} = suspicion {fmtNum(request.probability)} × damage weight {fmtNum(request.damage_weight)}
      </span>
      {!check.matches && (
        <>
          {" "}
          <Check ok={false}>the product is {fmtNum(check.product)}, not the expected gain in the run file</Check>
        </>
      )}
    </span>
  );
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
  // The optional columns appear only if the run file gives them for at least one proposal.
  const hasFactors = proposals.some((p) => p.request.probability !== undefined || p.request.damage_weight !== undefined);
  const hasAmount = proposals.some((p) => p.request.flagged_amount !== undefined);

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
              hint={first.request.follow_up ? "first in the engine's order · follow-up: the case has documents and is not proven yet" : "first in the engine's order"}
              actions={<RefChip id={first.request.transaction_id} />}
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
                  {first.request.flagged_amount !== undefined && (
                    <>
                      <dt>Flagged amount</dt>
                      <dd className="num">{fmtAmount(first.request.flagged_amount)} (sum of the case's flagged ledger entries)</dd>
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
                ? "as the run file states them; expected gain = suspicion × damage weight, gain per cost = gain / cost"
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
                    {hasFactors && <th className="r">Suspicion</th>}
                    {hasFactors && <th className="r">Damage weight</th>}
                    {hasAmount && <th className="r">Flagged amount</th>}
                    <th className="r">Expected gain</th>
                    <th className="r">Cost</th>
                    <th className="r">Gain per cost</th>
                    <th>Would move</th>
                  </tr>
                </thead>
                <tbody>
                  {proposals.map(({ request, index, linked }) => (
                    <tr key={index}>
                      <td className="r">{index + 1}</td>
                      <td>
                        <RefChip id={request.transaction_id} />
                        {request.follow_up && (
                          <div>
                            <span className="tag strong" title="The case already has documents and is not proven yet.">
                              follow-up
                            </span>
                          </div>
                        )}
                        {counted.has(request.transaction_id) && <div className="small">already counted</div>}
                        {!linked && <div className="small muted">no step in the event log</div>}
                      </td>
                      <td>{request.reason}</td>
                      <td>{request.expected}</td>
                      {hasFactors && <td className="r">{request.probability === undefined ? "" : fmtPct(request.probability)}</td>}
                      {hasFactors && <td className="r">{request.damage_weight === undefined ? "" : fmtNum(request.damage_weight)}</td>}
                      {hasAmount && <td className="r">{request.flagged_amount === undefined ? "" : fmtAmount(request.flagged_amount)}</td>}
                      <td className="r">
                        {fmtNum(request.expected_gain)}
                        {gainCheck(request)?.matches === false && (
                          <div>
                            <Check ok={false}>not suspicion × weight</Check>
                          </div>
                        )}
                      </td>
                      <td className="r">{fmtNum(request.cost)}</td>
                      <td className="r">{gainPerCost(request)}</td>
                      <td>
                        <Moves request={request} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
