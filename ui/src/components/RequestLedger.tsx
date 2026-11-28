// Request ledger: every line the sample client wrote, the cap, and the number of counted IDs
// (sent minus voided), as of the current replay step.

import { useApp } from "../app-context";
import { LEDGER_EVENT_LABEL, fmtTs, label, plural } from "../lib/format";
import { ledgerDetails } from "../lib/report";
import { requestBudget } from "../lib/view";
import type { RequestLedgerEntry } from "../types";
import { Card, Empty, RefChip } from "./bits";

interface PerId {
  key: string;
  caseName: string;
  transaction_id: string;
  sentAt: string | null;
  reason: string | null;
  expected: string | null;
  sentCount: number;
  voidedCount: number;
  /** Counts against the cap: its last "sent" line was not followed by a "voided" line. */
  counted: boolean;
  received: boolean | null;
  outcome: string | null;
}

function groupById(entries: RequestLedgerEntry[]): PerId[] {
  const groups = new Map<string, PerId>();
  for (const entry of entries) {
    if (entry.event === "accusation_sent" || entry.event === "accusation_answer") continue;
    const key = JSON.stringify([entry.case, entry.transaction_id]);
    let group = groups.get(key);
    if (!group) {
      group = {
        key,
        caseName: entry.case,
        transaction_id: entry.transaction_id,
        sentAt: null,
        reason: null,
        expected: null,
        sentCount: 0,
        voidedCount: 0,
        counted: false,
        received: null,
        outcome: null,
      };
      groups.set(key, group);
    }
    if (entry.event === "sent") {
      group.sentCount += 1;
      group.counted = true;
      group.sentAt = entry.ts;
      group.reason = entry.reason;
      group.expected = entry.expected;
    } else if (entry.event === "voided") {
      group.voidedCount += 1;
      group.counted = false;
    } else if (entry.event === "received") group.received = !entry.empty;
    else group.outcome = entry.outcome;
  }
  return [...groups.values()];
}

export function RequestLedger() {
  const { view, goToStep } = useApp();
  const visible = view.state.ledger;
  const entries = visible.map((l) => l.entry);
  const budget = requestBudget(view);
  const perId = groupById(entries);
  const hidden = view.run.request_ledger.length - visible.length;
  const over = budget.counted.length > budget.cap;

  return (
    <div>
      <div className="view-head">
        <h2>Request ledger</h2>
        <p>
          Sample requests are the scarce resource: each transaction ID sent counts on the public leaderboard. The ledger is
          written by the sample client, one line per event, and is shown here as it stands in the run file.
        </p>
      </div>

      <div className="tiles">
        <div className="tile">
          <div className="label">Counted IDs</div>
          <div className="value">
            {budget.counted.length} <span className="of">of cap {budget.cap}</span>
          </div>
          <div className="meter" role="img" aria-label={`${budget.counted.length} of ${budget.cap} used`}>
            <span style={{ width: `${budget.cap > 0 ? Math.min(100, (budget.counted.length / budget.cap) * 100) : 0}%` }} />
          </div>
          <div className="sub">
            {budget.sent} sent − {budget.voided} voided; an ID voided and sent again counts once
          </div>
        </div>
        <div className="tile">
          <div className="label">Left under the cap</div>
          <div className="value">{budget.remaining}</div>
          <div className="sub">
            {budget.cap} − {budget.counted.length} = {budget.remaining}
            {over && <strong> · above the cap</strong>}
          </div>
        </div>
        <div className="tile">
          <div className="label">Lines: sent / voided</div>
          <div className="value">
            {budget.sent} <span className="of">/ {budget.voided}</span>
          </div>
          <div className="sub">voided: logged as sent, never left the machine, checked against the leaderboard</div>
        </div>
        <div className="tile">
          <div className="label">Accusations sent</div>
          <div className="value">{budget.accusations}</div>
          <div className="sub">through the same gated client; none can be sent from this UI</div>
        </div>
      </div>

      {budget.perCase.length > 0 && (
        <p className="small muted" style={{ marginBottom: 12 }}>
          Counted per case: {budget.perCase.map((c) => `${c.name} ${c.counted}`).join(" · ")}. The cap of {budget.cap} is shown
          against all cases in this ledger.
        </p>
      )}
      {hidden > 0 && (
        <div className="banner">
          <div>
            {plural(hidden, "later ledger line")} {hidden === 1 ? "is" : "are"} not shown at step {view.state.step} of the replay.
          </div>
          <span className="spacer" />
          <button type="button" className="btn small" onClick={() => goToStep(view.state.total)}>
            Go to the last step
          </button>
        </div>
      )}

      {entries.length === 0 ? (
        <Empty>No request has been made at this step of the replay.</Empty>
      ) : (
        <>
          <Card title="Requests by transaction ID" hint="reason and expectation before, outcome after">
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>Transaction ID</th>
                    <th>Case</th>
                    <th>Sent</th>
                    <th>Reason</th>
                    <th>Expected before</th>
                    <th>Response</th>
                    <th>Outcome after</th>
                    <th>Counts</th>
                  </tr>
                </thead>
                <tbody>
                  {perId.map((group) => (
                    <tr key={group.key}>
                      <td>
                        <RefChip id={group.transaction_id} />
                      </td>
                      <td>{group.caseName}</td>
                      <td className="nowrap">{group.sentAt ? fmtTs(group.sentAt) : <span className="muted">no "sent" line</span>}</td>
                      <td>{group.reason ?? <span className="muted">not stated</span>}</td>
                      <td>{group.expected ?? <span className="muted">not stated</span>}</td>
                      <td>
                        {group.received === null ? <span className="muted">none yet</span> : group.received ? "document received" : "empty response"}
                      </td>
                      <td>{group.outcome ?? <span className="muted">not recorded</span>}</td>
                      <td className="nowrap">
                        {group.counted ? <strong>counted</strong> : <span>not counted (voided)</span>}
                        {group.sentCount > 1 && (
                          <div className="small muted">
                            sent {group.sentCount} times, voided {group.voidedCount}
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                  {perId.length === 0 && (
                    <tr>
                      <td colSpan={8} className="small muted">
                        No document request at this step.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </Card>
          <Card title="All ledger lines" hint={`${plural(entries.length, "line")}, in file order`}>
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th className="r">Line</th>
                    <th>Time</th>
                    <th>Case</th>
                    <th>Event</th>
                    <th>Transaction ID</th>
                    <th>Details</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map(({ entry, index, linked }) => (
                    <tr key={index}>
                      <td className="r">{index + 1}</td>
                      <td className="nowrap">{fmtTs(entry.ts)}</td>
                      <td>{entry.case}</td>
                      <td className="nowrap">
                        <strong>{label(LEDGER_EVENT_LABEL, entry.event)}</strong>
                        {!linked && <div className="small muted">no step in the event log</div>}
                      </td>
                      <td>
                        {"transaction_id" in entry ? (
                          <RefChip id={entry.transaction_id} />
                        ) : entry.event === "accusation_sent" ? (
                          <span className="chips">
                            {entry.transaction_ids.map((id, i) => (
                              <RefChip key={`${id}-${i}`} id={id} />
                            ))}
                          </span>
                        ) : null}
                      </td>
                      <td style={{ overflowWrap: "anywhere" }}>{ledgerDetails(entry)}</td>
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
