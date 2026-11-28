// Case file per person: from the conclusion back to the record. For each case of the person:
// the auditor's decision, the evidence chain (signals with their exoneration test, evidence with
// its source), the open suspicion calculation, the proof level and the amount formula.

import { useEffect, useState, type ReactNode } from "react";
import { useApp } from "../app-context";
import { evidenceDecision, evidenceDecisionKey, linkDecision, linkDecisionKey, type EffectiveDecision } from "../lib/decisions";
import {
  EVENT_LABEL,
  EVIDENCE_KIND_LABEL,
  EXONERATION_LABEL,
  KIND_LABEL,
  PROOF_LEVELS,
  QUEUE_LABEL,
  VERIFICATION_LABEL,
  fmtNum,
  fmtPct,
  fmtTs,
  humanize,
  label,
} from "../lib/format";
import { personOfUser } from "../lib/model";
import type { ReplayLink } from "../lib/replay";
import { evidenceOfCase, firstStep, linksOfPerson, personsWithLinks, personsWithoutLinks, signalsOfCase } from "../lib/view";
import type { Evidence, ExonerationResult, Person, Signal } from "../types";
import {
  Card,
  Empty,
  NoCitation,
  ProofPips,
  RefChip,
  RefChips,
  SourceCite,
  SourceList,
  StatusBadge,
  StepLink,
  Suspicion,
} from "./bits";
import { AmountFormula, SuspicionCalculation } from "./Calculations";
import { AuditorSummary } from "./Overview";

/** How many persons are listed in each group before the search field has to be used. */
const MAX_LISTED = 200;

/** Accept / reject by the auditor. Kept in local state; engine figures are never changed by it. */
function DecisionControls({
  decisionKey,
  decision,
  recorded,
  withdrawn,
  what,
}: {
  decisionKey: string;
  decision: EffectiveDecision | null;
  /** Whether the run file records a decision for this item (at this step). */
  recorded: boolean;
  /** Whether the recorded decision was withdrawn in this session. */
  withdrawn: boolean;
  what: string;
}) {
  const { decide } = useApp();
  const [note, setNote] = useState(decision?.note ?? "");
  useEffect(() => setNote(decision?.note ?? ""), [decision?.note, decisionKey]);
  const set = (verdict: "accepted" | "rejected") => decide(decisionKey, verdict, note.trim() === "" ? null : note.trim());
  return (
    <div>
      <div className="decision-row">
        <button type="button" className="btn small" aria-pressed={decision?.verdict === "accepted"} onClick={() => set("accepted")}>
          <span aria-hidden="true">✓</span> Accept {what}
        </button>
        <button type="button" className="btn small" aria-pressed={decision?.verdict === "rejected"} onClick={() => set("rejected")}>
          <span aria-hidden="true">✗</span> Reject {what}
        </button>
        {decision?.origin === "session" || withdrawn ? (
          <button type="button" className="btn small" onClick={() => decide(decisionKey, null)}>
            {recorded || withdrawn ? "Restore recorded decision" : "Undo"}
          </button>
        ) : decision ? (
          <button type="button" className="btn small" onClick={() => decide(decisionKey, "open")}>
            Withdraw
          </button>
        ) : null}
        <input
          className="note-input"
          type="text"
          value={note}
          placeholder="Note (optional)"
          aria-label={`Note on ${what}`}
          onChange={(event) => setNote(event.target.value)}
          onBlur={() => {
            const next = note.trim() === "" ? null : note.trim();
            if (decision && decision.origin === "session" && next !== decision.note) decide(decisionKey, decision.verdict, next);
          }}
        />
      </div>
      <div className="decision-state" style={{ marginTop: 4 }}>
        {decision ? (
          <>
            <strong>{decision.verdict === "accepted" ? "Accepted" : "Rejected"}</strong> by {decision.by}, {fmtTs(decision.ts)} (
            {decision.origin === "session" ? "this session, not yet in the run file" : "recorded in the run file"})
            {decision.note && <> · note: {decision.note}</>}
          </>
        ) : withdrawn ? (
          <>
            <strong>Open.</strong> The decision recorded in the run file was withdrawn in this session.
          </>
        ) : (
          <>
            <strong>Open.</strong> No decision by the auditor yet.
          </>
        )}
      </div>
    </div>
  );
}

const EXO_MARK: Record<ExonerationResult, string> = {
  pending: "…",
  not_testable: "?",
  innocent_explanation_holds: "✓",
  innocent_explanation_refuted: "✗",
};

export function ExonerationResultLabel({ result }: { result: ExonerationResult }) {
  return (
    <span className="check">
      <span className="mark-na" aria-hidden="true">
        {EXO_MARK[result] ?? "?"}
      </span>
      <span>{label(EXONERATION_LABEL, result)}</span>
    </span>
  );
}

export function SignalItem({ signal, linkUserId }: { signal: Signal; linkUserId: string | null }) {
  const test = signal.exoneration_test;
  const forThisUser = linkUserId !== null && signal.user_ids.includes(linkUserId);
  return (
    <li>
      <span className="node" aria-hidden="true" />
      <div className="item-head">
        <strong>Signal</strong>
        <RefChip id={signal.signal_id} />
        <span>rule {humanize(signal.rule)}</span>
        <span>
          user IDs <span className="mono">{signal.user_ids.join(", ") || "none"}</span>
        </span>
        {!forThisUser && linkUserId !== null && <span className="tag">other user ID</span>}
        <StepLink id={signal.signal_id} />
      </div>
      <div className="statement">{signal.statement}</div>
      <SourceList sources={signal.sources} />
      <div className="exo">
        <div className="exo-head">
          <span className="tag">Exoneration test</span>
          <span>{humanize(test.name)}</span>
          <ExonerationResultLabel result={test.result} />
        </div>
        <p style={{ marginTop: 3 }}>{test.reason}</p>
        <SourceList sources={test.sources} />
      </div>
    </li>
  );
}

function EvidenceItem({ evidence, link }: { evidence: Evidence; link: ReplayLink }) {
  const { view, session } = useApp();
  const decision = evidenceDecision(session, view.state, evidence.evidence_id);
  const sessionEntry = session[evidenceDecisionKey(evidence.evidence_id)];
  const recorded = view.state.evidence_decisions.has(evidence.evidence_id);
  const pointsTo = evidence.points_to_user_id;
  const other = pointsTo !== null && pointsTo !== link.user_id ? personOfUser(view.index, pointsTo) : null;
  const cited = link.proof_evidence_ids.includes(evidence.evidence_id);
  return (
    <li>
      <span className="node evidence" aria-hidden="true" />
      <div className="item-head">
        <strong>Evidence</strong>
        <RefChip id={evidence.evidence_id} />
        <span>{label(EVIDENCE_KIND_LABEL, evidence.kind)}</span>
        {cited && <span className="tag strong">cited for the proof level</span>}
        <StepLink id={evidence.evidence_id} />
      </div>
      <div className="statement">{evidence.statement}</div>
      <div className="kv-inline" style={{ margin: "4px 0 6px" }}>
        <span>
          Points to:{" "}
          <strong>
            {pointsTo === null ? (
              "no user ID"
            ) : pointsTo === link.user_id ? (
              <>
                <span className="mono">{pointsTo}</span> (this person's user ID)
              </>
            ) : (
              <>
                <span className="mono">{pointsTo}</span> ({other ? other.name : "no person mapped"}): does not count for this person
              </>
            )}
          </strong>
        </span>
        <span>
          Verification: <strong>{label(VERIFICATION_LABEL, evidence.verification.method)}</strong>
        </span>
        <span>
          <strong>{evidence.verification.usable ? "Usable as proof" : "✗ Not usable as proof"}</strong>
        </span>
      </div>
      <SourceCite source={evidence.source} />
      <div style={{ marginTop: 6 }}>
        <DecisionControls
          decisionKey={evidenceDecisionKey(evidence.evidence_id)}
          decision={decision}
          recorded={recorded}
          withdrawn={sessionEntry?.verdict === "open"}
          what="evidence"
        />
      </div>
    </li>
  );
}

function ProofLadder({ link }: { link: ReplayLink }) {
  const { view } = useApp();
  const min = view.run.thresholds.accuse_min_proof_level;
  return (
    <div>
      <ol className="ladder" aria-label={`Proof level ${link.proof_level} of 4`}>
        {[...PROOF_LEVELS].reverse().map(({ level, long }) => {
          const steps = link.proof_steps.filter((s) => s.level === level);
          return (
            <li
              key={level}
              className={`${level <= link.proof_level ? "reached" : ""}${level === link.proof_level ? " current" : ""}${level === min - 1 ? " threshold" : ""}`}
            >
              <span aria-hidden="true">{level === link.proof_level ? "▶" : level < link.proof_level ? "✓" : ""}</span>
              <span className="num">{level}</span>
              <span>
                {long}
                {level === min && <span className="muted"> (accusation threshold: this level or higher)</span>}
                {level === link.proof_level && <span className="sr-only"> (current level)</span>}
                {steps.map((step, i) => (
                  <span key={i} className="proof-step">
                    <span className="muted">Reached because: </span>
                    {step.statement} <RefChips ids={[...step.evidence_ids, ...step.signal_ids]} />
                  </span>
                ))}
              </span>
            </li>
          );
        })}
      </ol>
      {link.proof_note !== null && (
        <p className="small" style={{ marginTop: 6 }}>
          <span className="muted">Engine's remark on this level: </span>
          {link.proof_note}
        </p>
      )}
      <div className="kv-inline" style={{ marginTop: 8 }}>
        <span>
          Evidence cited for this level: <RefChips ids={link.proof_evidence_ids} />
        </span>
      </div>
    </div>
  );
}

function proposalText(link: ReplayLink, minP: number, minLevel: number): ReactNode {
  const p = link.posterior_probability;
  switch (link.status) {
    case "ready_to_accuse":
      return (
        <>
          <strong>The engine proposes an accusation:</strong> suspicion {fmtPct(p)} and proof level {link.proof_level} meet both
          thresholds. Whether to accuse is your decision; nothing is sent from this screen.
        </>
      );
    case "accused":
      return (
        <>
          <strong>An accusation is recorded in the event log</strong> for this person and case.
        </>
      );
    case "cleared":
      return (
        <>
          <strong>The engine cleared this person:</strong> {link.cleared_reason ?? "no reason in the run file"}
          {link.cleared_refs.length > 0 && (
            <>
              {" "}
              <span className="small muted">Based on </span>
              <RefChips ids={link.cleared_refs} />
            </>
          )}
        </>
      );
    case "candidate": {
      const missing: string[] = [];
      if (p === null || p < minP) missing.push(`suspicion ${fmtPct(p)} is below ${fmtPct(minP)}`);
      if (link.proof_level < minLevel) missing.push(`proof level ${link.proof_level} is below ${minLevel}`);
      return (
        <>
          <strong>Not ready to accuse:</strong> {missing.join(" and ") || "the thresholds are not met"}.
        </>
      );
    }
  }
}

function LinkSection({ link }: { link: ReplayLink }) {
  const { view, session, goToStep } = useApp();
  const { index, run } = view;
  const c = index.cases.get(link.case_id);
  const signals = signalsOfCase(view, link.case_id);
  const evidence = evidenceOfCase(view, link.case_id);
  const chain = [
    ...signals.map((signal) => ({ kind: "signal" as const, step: firstStep(view, signal.signal_id), signal })),
    ...evidence.map((item) => ({ kind: "evidence" as const, step: firstStep(view, item.evidence_id), evidence: item })),
  ].sort((a, b) => a.step - b.step || (a.kind === b.kind ? 0 : a.kind === "signal" ? -1 : 1));
  const decision = linkDecision(session, link);
  const sessionEntry = session[linkDecisionKey(link.person_id, link.case_id)];
  const contested = link.proof_evidence_ids.filter((id) => evidenceDecision(session, view.state, id)?.verdict === "rejected");
  const timeline = index.prepared.events
    .map((event, i) => ({ event, step: i + 1 }))
    .filter(({ event, step }) => step <= view.state.step && event.person_id === link.person_id && event.case_id === link.case_id);

  return (
    <section className="card" id={`case-${link.case_id}`}>
      <div className="link-head">
        <h3>
          <span className="mono">{link.case_id}</span> · {c ? c.title : "case not in run file"}
        </h3>
        {c && <span className="tag">{label(KIND_LABEL, c.kind)}</span>}
        {c && <span className={c.queue === "fraud_candidate" ? "tag" : "tag strong"}>{label(QUEUE_LABEL, c.queue)}</span>}
        <StatusBadge status={link.status} />
        <span className="badge">
          Suspicion <Suspicion p={link.posterior_probability} />
        </span>
        <ProofPips level={link.proof_level} />
      </div>

      {!link.in_event_log && (
        <div className="banner warn">
          <div>
            <div className="banner-title">Not in the event log</div>
            This link is listed in person_case_links, but no event names it. It is shown as the run file states it and
            cannot be replayed.
          </div>
        </div>
      )}

      {c && (
        <p style={{ marginBottom: 12, maxWidth: "95ch" }}>
          {c.summary}{" "}
          <span className="small muted">
            (Engine summary under user ID <span className="mono">{link.user_id ?? "unknown"}</span>; it carries no citation of
            its own, its support is the chain below.)
          </span>
        </p>
      )}

      <div className="decision-box">
        <div className="who">Auditor's decision</div>
        <p style={{ marginTop: 4 }}>{proposalText(link, run.thresholds.accuse_min_probability, run.thresholds.accuse_min_proof_level)}</p>
        <DecisionControls
          decisionKey={linkDecisionKey(link.person_id, link.case_id)}
          decision={decision}
          recorded={link.auditor_decision !== null}
          withdrawn={sessionEntry?.verdict === "open"}
          what="finding"
        />
        <div style={{ marginTop: 6 }}>
          <AuditorSummary link={link} />
        </div>
        {contested.length > 0 && (
          <p className="check bad" style={{ marginTop: 6, display: "block" }}>
            <span aria-hidden="true">✗ </span>
            The engine's proof level {link.proof_level} relies on {contested.join(", ")}, which the auditor rejected. The figures
            on this page are the engine's and are not recomputed here: rerun the engine without this evidence before accusing.
          </p>
        )}
      </div>

      <div className="grid halves" style={{ marginTop: 16 }}>
        <div>
          <h4 className="sub-title">
            Evidence chain · {signals.length} signal{signals.length === 1 ? "" : "s"}, {evidence.length} evidence item
            {evidence.length === 1 ? "" : "s"}
          </h4>
          {chain.length === 0 ? (
            <p className="small muted">Nothing is recorded for this case at this step of the replay.</p>
          ) : (
            <ol className="chain">
              {chain.map((item) =>
                item.kind === "signal" ? (
                  <SignalItem key={item.signal.signal_id} signal={item.signal} linkUserId={link.user_id} />
                ) : (
                  <EvidenceItem key={item.evidence.evidence_id} evidence={item.evidence} link={link} />
                ),
              )}
            </ol>
          )}
        </div>
        <div>
          <div className="block">
            <h4 className="sub-title">Suspicion: open calculation</h4>
            <SuspicionCalculation link={link} />
          </div>
          <div className="block">
            <h4 className="sub-title">Proof level {link.proof_level} of 4</h4>
            <ProofLadder link={link} />
          </div>
          <div className="block">
            <h4 className="sub-title">Amount of the case</h4>
            {c ? <AmountFormula c={c} /> : <p className="small muted">The case is not in the run file.</p>}
          </div>
          {c && c.standard_refs.length > 0 && (
            <div className="block">
              <h4 className="sub-title">Standards</h4>
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {c.standard_refs.map((ref, i) => (
                  <li key={i}>
                    {ref.standard}
                    {ref.url !== null && (
                      <>
                        {" "}
                        <span className="small muted mono" style={{ overflowWrap: "anywhere" }}>
                          {ref.url}
                        </span>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>

      {timeline.length > 0 && (
        <details className="more" style={{ marginTop: 16 }}>
          <summary>
            Event log of this person and case ({timeline.length} step{timeline.length === 1 ? "" : "s"})
          </summary>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th className="r">Step</th>
                  <th>Time</th>
                  <th>Event</th>
                  <th>Summary</th>
                  <th>Refs</th>
                </tr>
              </thead>
              <tbody>
                {timeline.map(({ event, step }) => (
                  <tr key={step} className={`clickable${step === view.state.step ? " current" : ""}`} onClick={() => goToStep(step)}>
                    <td className="r">{step}</td>
                    <td className="nowrap">{fmtTs(event.ts)}</td>
                    <td className="nowrap">{label(EVENT_LABEL, event.type)}</td>
                    <td>{event.summary}</td>
                    <td>
                      <RefChips ids={event.refs} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}

function PersonHeader({ person, personId }: { person: Person | null; personId: string }) {
  const { view, goToTab } = useApp();
  const users = view.index.usersByPerson.get(personId) ?? [];
  const moving = view.state.next_requests.filter((n) => n.request.moves_person_ids.includes(personId));
  if (!person) {
    return (
      <Card>
        <div className="person-head">
          <h2 className="mono">{personId}</h2>
        </div>
        <p className="check bad" style={{ marginTop: 6 }}>
          This person ID is named by a link or event, but the run file has no staff record for it. Name and employee number
          are unknown, so no accusation can be based on it.
        </p>
      </Card>
    );
  }
  return (
    <Card>
      <div className="person-head">
        <h2>{person.name}</h2>
        <span>
          Employee number <strong className="mono">{person.employee_number}</strong>
        </span>
        <span className="muted">
          {person.role ?? "role not stated"} · {person.department ?? "department not stated"}
        </span>
      </div>
      <div className="grid halves" style={{ marginTop: 10 }}>
        <div>
          <h4 className="sub-title">Staff record</h4>
          <SourceCite source={person.source} />
        </div>
        <div>
          <h4 className="sub-title">From user ID to person</h4>
          {users.length === 0 ? (
            <p className="small muted">No user ID is mapped to this person in the run file.</p>
          ) : (
            <div className="stack">
              {users.map((user) => (
                <div key={user.user_id}>
                  <div className="small" style={{ marginBottom: 4 }}>
                    The ledger shows user ID <strong className="mono">{user.user_id}</strong>; the staff records map it to{" "}
                    {person.name}.
                  </div>
                  {user.mapping_source ? <SourceCite source={user.mapping_source} /> : <NoCitation what="Mapping" />}
                  <div className="small" style={{ marginTop: 4 }}>
                    <span className="muted">What would prove who sat at the keyboard: </span>
                    {user.keyboard_proof_needed ?? <span className="muted">not stated in the run file</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
      {moving.length > 0 && (
        <p className="small" style={{ marginTop: 10 }}>
          <span className="muted">Proposed requests that would move this person: </span>
          {moving.map((n, i) => (
            <span key={n.index}>
              {i > 0 && ", "}
              <span className="mono">{n.request.transaction_id}</span> (expected gain {fmtNum(n.request.expected_gain)})
            </span>
          ))}
          {" · "}
          <button type="button" className="linkish" onClick={() => goToTab("next")}>
            next request and why
          </button>
        </p>
      )}
    </Card>
  );
}

export function CaseFile({ focusCaseId }: { focusCaseId: string | null }) {
  const { view, selectedPersonId, openPerson } = useApp();
  const [query, setQuery] = useState("");
  const allRows = personsWithLinks(view);
  // Find a person by name, employee number, person ID or one of the user IDs.
  const needle = query.trim().toLowerCase();
  const matches = (personId: string, person: Person | null) =>
    needle === "" ||
    [personId, person?.name, person?.employee_number, ...(view.index.usersByPerson.get(personId) ?? []).map((u) => u.user_id)].some(
      (text) => typeof text === "string" && text.toLowerCase().includes(needle),
    );
  const rows = allRows.filter((row) => matches(row.person_id, row.person));
  const without = personsWithoutLinks(view).filter((person) => matches(person.person_id, person));
  const personId = selectedPersonId ?? allRows[0]?.person_id ?? null;
  const links = personId === null ? [] : linksOfPerson(view, personId);

  useEffect(() => {
    if (focusCaseId === null) return;
    const element = document.getElementById(`case-${focusCaseId}`);
    if (element && typeof element.scrollIntoView === "function") element.scrollIntoView({ block: "start", behavior: "auto" });
  }, [focusCaseId, personId]);

  return (
    <div>
      <div className="view-head">
        <h2>Case files</h2>
        <p>One file per person. Each statement carries its source; select a source to see where else it is cited.</p>
      </div>
      <div className="case-layout">
        <nav className="card person-list" aria-label="Persons">
          <input
            className="note-input"
            type="search"
            value={query}
            placeholder="Find by name, employee number or user ID"
            aria-label="Find a person"
            onChange={(event) => setQuery(event.target.value)}
            style={{ width: "calc(100% - 8px)", margin: "4px 4px 2px" }}
          />
          <div className="list-label">With a finding at this step ({rows.length})</div>
          {rows.length === 0 && (
            <p className="small muted" style={{ padding: "4px 10px 8px" }}>
              {needle === "" ? "None yet." : "No match."}
            </p>
          )}
          {rows.length > MAX_LISTED && (
            <p className="small muted" style={{ padding: "0 10px 4px" }}>
              The {MAX_LISTED} strongest are listed; use the search field for the others.
            </p>
          )}
          {rows.slice(0, MAX_LISTED).map((row) => {
            const top = row.links[0]!;
            return (
              <button
                key={row.person_id}
                type="button"
                className="person-item"
                aria-current={row.person_id === personId}
                onClick={() => openPerson(row.person_id)}
              >
                <div className="name">{row.person?.name ?? `${row.person_id} (not in run file)`}</div>
                <div className="meta">
                  <StatusBadge status={top.status} />
                  <Suspicion p={top.posterior_probability} />
                  <ProofPips level={top.proof_level} compact />
                </div>
                {row.links.length > 1 && <div className="meta">{row.links.length} cases</div>}
              </button>
            );
          })}
          {without.length > 0 && (
            <details className="more" style={{ padding: "8px 10px" }}>
              <summary>Without a finding at this step ({without.length})</summary>
              {without.length > MAX_LISTED && (
                <p className="small muted" style={{ padding: "0 0 4px" }}>
                  The first {MAX_LISTED} are listed; use the search field for the others.
                </p>
              )}
              {without.slice(0, MAX_LISTED).map((person) => (
                <button
                  key={person.person_id}
                  type="button"
                  className="person-item"
                  aria-current={person.person_id === personId}
                  onClick={() => openPerson(person.person_id)}
                >
                  <div className="name" style={{ fontWeight: 500 }}>
                    {person.name}
                  </div>
                </button>
              ))}
            </details>
          )}
        </nav>
        <div className="stack" style={{ minWidth: 0 }}>
          {personId === null ? (
            <Empty>No person is linked to a case at this step of the replay. Move the replay forward.</Empty>
          ) : (
            <>
              <PersonHeader person={view.index.persons.get(personId) ?? null} personId={personId} />
              {links.length === 0 ? (
                <Empty>No finding for this person at this step of the replay.</Empty>
              ) : (
                links.map((link) => <LinkSection key={link.case_id} link={link} />)
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
