// "Checked and cleared": what was looked at and let go, with the reason, so a cleared item never
// silently disappears. Plus a separate queue for errors without benefit to anyone (ISA 240
// distinguishes error from fraud).

import { useApp } from "../app-context";
import { KIND_LABEL, fmtAmount, humanize, label } from "../lib/format";
import { caseVisible, linksOfCase, signalsOfCase } from "../lib/view";
import type { Case } from "../types";
import { Card, Empty, PersonLink, ProofPips, RefChips, StatusBadge, StepLink, Suspicion, SourceList, useShowMore } from "./bits";
import { ExonerationResultLabel } from "./CaseFile";

function CaseTests({ c }: { c: Case }) {
  const { view } = useApp();
  const signals = signalsOfCase(view, c.case_id);
  if (signals.length === 0) return <p className="small muted">No signal is recorded for this case at this step.</p>;
  return (
    <div className="stack">
      {signals.map((signal) => (
        <div key={signal.signal_id} className="exo" style={{ marginTop: 0 }}>
          <div className="exo-head">
            <span className="mono">{signal.signal_id}</span>
            <span>{signal.statement}</span>
          </div>
          <div className="exo-head" style={{ marginTop: 4 }}>
            <span className="tag">Exoneration test</span>
            <span>{humanize(signal.exoneration_test.name)}</span>
            <ExonerationResultLabel result={signal.exoneration_test.result} />
            <StepLink id={signal.signal_id} />
          </div>
          <p style={{ marginTop: 3 }}>{signal.exoneration_test.reason}</p>
          <SourceList sources={signal.exoneration_test.sources} />
        </div>
      ))}
    </div>
  );
}

function CaseCard({ c, mode }: { c: Case; mode: "cleared" | "error" }) {
  const { view } = useApp();
  const links = linksOfCase(view, c.case_id);
  return (
    <Card
      title={
        <>
          <span className="mono">{c.case_id}</span> · {c.title}
        </>
      }
      hint={label(KIND_LABEL, c.kind)}
    >
      <p style={{ marginBottom: 10 }}>{c.summary}</p>
      <div className="grid halves">
        <div>
          <h4 className="sub-title">{mode === "cleared" ? "Persons and reason" : "Persons involved"}</h4>
          {links.length === 0 ? (
            <p className="small muted">No person is linked to this case at this step.</p>
          ) : (
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>Person</th>
                    <th>Status</th>
                    <th className="r">Suspicion</th>
                    <th>Proof</th>
                    {mode === "cleared" && <th>Cleared because</th>}
                  </tr>
                </thead>
                <tbody>
                  {links.map((link) => (
                    <tr key={link.person_id}>
                      <td>
                        <PersonLink personId={link.person_id} caseId={link.case_id} />
                      </td>
                      <td>
                        <StatusBadge status={link.status} />
                      </td>
                      <td className="r">
                        <Suspicion p={link.posterior_probability} />
                      </td>
                      <td>
                        <ProofPips level={link.proof_level} compact />
                      </td>
                      {mode === "cleared" && (
                        <td>
                          {link.status === "cleared" ? (
                            <>
                              {link.cleared_reason ?? <span className="muted">no reason in the run file</span>}
                              {link.cleared_refs.length > 0 && (
                                <div className="small muted" style={{ marginTop: 2 }}>
                                  based on <RefChips ids={link.cleared_refs} />
                                </div>
                              )}
                            </>
                          ) : (
                            <span className="muted">not cleared</span>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {mode === "error" && (
            <p className="small" style={{ marginTop: 8 }}>
              <span className="muted">Net amount: </span>
              {c.amount ? <strong className="num">{fmtAmount(c.amount.net, c.amount.currency)}</strong> : "none in the run file"}
              <span className="muted"> · the formula is in the person's case file</span>
            </p>
          )}
        </div>
        <div>
          <h4 className="sub-title">What was tested</h4>
          <CaseTests c={c} />
        </div>
      </div>
    </Card>
  );
}

export function ClearedView() {
  const { view } = useApp();
  const visibleCases = view.run.cases.filter((c) => caseVisible(view, c));
  // A case belongs in the cleared list if the engine queued it as cleared, or a person on it was cleared.
  const cleared = visibleCases.filter(
    (c) => c.queue !== "error_no_benefit" && (c.queue === "cleared" || linksOfCase(view, c.case_id).some((l) => l.status === "cleared")),
  );
  const errors = visibleCases.filter((c) => c.queue === "error_no_benefit");
  const hiddenCleared = view.run.cases.filter((c) => c.queue === "cleared").length - cleared.filter((c) => c.queue === "cleared").length;
  const clearedList = useShowMore(cleared.length, "cleared cases", 30, 100);
  const errorList = useShowMore(errors.length, "cases in the error queue", 30, 100);

  return (
    <div>
      <div className="view-head">
        <h2>Checked and cleared</h2>
        <p>
          Suspicion is not proof. Every candidate gets an exoneration test; what the test clears stays here with the reason,
          so the auditor can see what was looked at and why it was let go.
        </p>
      </div>
      {cleared.length === 0 ? (
        <Empty>
          Nothing has been cleared at this step of the replay
          {hiddenCleared > 0 && ` (${hiddenCleared} cleared case${hiddenCleared === 1 ? "" : "s"} appear later in the log)`}.
        </Empty>
      ) : (
        <div className="stack">
          {cleared.slice(0, clearedList.shown).map((c) => (
            <CaseCard key={c.case_id} c={c} mode="cleared" />
          ))}
          {clearedList.more}
        </div>
      )}

      <div className="view-head" style={{ marginTop: 28 }}>
        <h2>Errors without benefit</h2>
        <p>
          A separate queue, following ISA 240: an error that benefits no one is not fraud. These cases are reported as
          errors and lead to no accusation.
        </p>
      </div>
      {errors.length === 0 ? (
        <Empty>No case is in the error queue at this step of the replay.</Empty>
      ) : (
        <div className="stack">
          {errors.slice(0, errorList.shown).map((c) => (
            <CaseCard key={c.case_id} c={c} mode="error" />
          ))}
          {errorList.more}
        </div>
      )}
    </div>
  );
}
