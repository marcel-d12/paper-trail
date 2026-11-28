// Overview: who stands where (suspicion against proof level), the person network, and the
// persons-found curve. Everything shown is the replayed state at the current step.

import { useApp } from "../app-context";
import { evidenceDecision, linkDecision } from "../lib/decisions";
import { STATUS_LABEL, fmtAmount, fmtPct, plural, proofLabel } from "../lib/format";
import type { ReplayLink } from "../lib/replay";
import { compareLinks, evidenceOfCase, requestBudget, statusCounts } from "../lib/view";
import type { LinkStatus } from "../types";
import { Card, PersonLink, ProofPips, SourceCite, StatusBadge, StatusGlyph, Suspicion } from "./bits";
import { Curve } from "./Curve";
import { Network } from "./Network";
import { Scatter } from "./Scatter";

/** What the auditor has decided on a link's evidence, in a few words. */
export function AuditorSummary({ link }: { link: ReplayLink }) {
  const { view, session } = useApp();
  const conclusion = linkDecision(session, link);
  const evidence = evidenceOfCase(view, link.case_id);
  const decisions = evidence.map((e) => ({ id: e.evidence_id, decision: evidenceDecision(session, view.state, e.evidence_id) }));
  const accepted = decisions.filter((d) => d.decision?.verdict === "accepted").length;
  const rejected = decisions.filter((d) => d.decision?.verdict === "rejected");
  const contested = rejected.filter((d) => link.proof_evidence_ids.includes(d.id));
  return (
    <span className="small">
      {conclusion ? <strong>Finding {conclusion.verdict}. </strong> : null}
      {evidence.length === 0 ? (
        <span className="muted">no evidence yet</span>
      ) : (
        <>
          {accepted} of {evidence.length} evidence accepted
          {rejected.length > 0 && `, ${rejected.length} rejected`}
        </>
      )}
      {contested.length > 0 && (
        <>
          {" "}
          <span className="tag strong" title="The auditor rejected evidence that the engine's proof level relies on.">
            proof contested
          </span>
        </>
      )}
    </span>
  );
}

export function LinkTable({ links }: { links: ReplayLink[] }) {
  const { view, openPerson, selectedPersonId } = useApp();
  return (
    <div className="table-wrap">
      <table className="data">
        <thead>
          <tr>
            <th>Person</th>
            <th>Case</th>
            <th>Status</th>
            <th className="r">Suspicion</th>
            <th>Proof level</th>
            <th>Auditor</th>
          </tr>
        </thead>
        <tbody>
          {links.map((link) => {
            const c = view.index.cases.get(link.case_id);
            const person = view.index.persons.get(link.person_id);
            return (
              <tr
                key={`${link.person_id}\u0000${link.case_id}`}
                className={`clickable${link.person_id === selectedPersonId ? " current" : ""}`}
                onClick={() => openPerson(link.person_id, link.case_id)}
              >
                <td>
                  <PersonLink personId={link.person_id} caseId={link.case_id} />
                  <div className="small muted">
                    <span className="mono">{person?.employee_number ?? "no employee number"}</span> · user{" "}
                    <span className="mono">{link.user_id ?? "unknown"}</span>
                  </div>
                </td>
                <td>
                  <span className="mono">{link.case_id}</span>
                  <div className="small muted">{c?.title ?? "not in run file"}</div>
                </td>
                <td>
                  <StatusBadge status={link.status} />
                  {!link.in_event_log && <div className="small muted">not in the event log</div>}
                </td>
                <td className="r">
                  <Suspicion p={link.posterior_probability} />
                </td>
                <td>
                  <ProofPips level={link.proof_level} compact />
                  <div className="small muted">{proofLabel(link.proof_level)}</div>
                </td>
                <td>
                  <AuditorSummary link={link} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

const TILE_STATUSES: LinkStatus[] = ["ready_to_accuse", "accused", "candidate", "cleared"];

export function Overview() {
  const { view, goToTab } = useApp();
  const { run } = view;
  const counts = statusCounts(view);
  const budget = requestBudget(view);
  const links = [...view.links].sort(compareLinks);
  const personsLinked = new Set(view.links.map((l) => l.person_id)).size;
  const m = run.materiality;

  return (
    <div>
      <div className="view-head">
        <h2>Overview</h2>
        <p>
          The engine proposes, with its sources and its calculation. A person is ready to accuse only if suspicion is at
          least {fmtPct(run.thresholds.accuse_min_probability)} and the proof level is at least{" "}
          {run.thresholds.accuse_min_proof_level} ({proofLabel(run.thresholds.accuse_min_proof_level)}). Whether to accuse
          is the auditor's decision.
        </p>
      </div>

      <div className="tiles">
        <div className="tile">
          <div className="label">Persons with a finding</div>
          <div className="value">
            {personsLinked} <span className="of">of {run.persons.length} in the staff records</span>
          </div>
          <div className="sub">{plural(view.links.length, "person-case link")} at this step</div>
        </div>
        <div className="tile">
          <div className="label">Status of the links</div>
          <div style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "1px 10px", marginTop: 4 }}>
            {TILE_STATUSES.map((status) => (
              <span key={status} style={{ display: "contents" }}>
                <strong className="num" style={{ textAlign: "right" }}>
                  {counts[status]}
                </strong>
                <span className="badge" style={{ fontWeight: 500 }}>
                  <StatusGlyph status={status} /> {STATUS_LABEL[status]}
                </span>
              </span>
            ))}
          </div>
        </div>
        <div className="tile">
          <div className="label">Document requests counted</div>
          <div className="value">
            {budget.counted.length} <span className="of">of cap {budget.cap}</span>
          </div>
          <div className="meter" role="img" aria-label={`${budget.counted.length} of ${budget.cap} requests used`}>
            <span style={{ width: `${budget.cap > 0 ? Math.min(100, (budget.counted.length / budget.cap) * 100) : 0}%` }} />
          </div>
          <div className="sub">
            {budget.sent} sent − {budget.voided} voided ·{" "}
            <button type="button" className="linkish" onClick={() => goToTab("ledger")}>
              request ledger
            </button>
          </div>
        </div>
        <div className="tile">
          <div className="label">Overall materiality</div>
          {m ? (
            <>
              <div className="value">{fmtAmount(m.overall, m.currency)}</div>
              <div className="sub">
                performance {m.performance === null ? "not stated" : fmtAmount(m.performance, m.currency)} · trivial{" "}
                {m.trivial === null ? "not stated" : fmtAmount(m.trivial, m.currency)}
                <div className="source-inline">
                  <SourceCite source={m.source} />
                </div>
              </div>
            </>
          ) : (
            <>
              <div className="value">
                <span className="of">not stated</span>
              </div>
              <div className="sub">The run file carries no materiality; amounts are shown without a ratio.</div>
            </>
          )}
        </div>
      </div>

      <div className="grid two">
        <Card title="Suspicion against proof level" hint="one mark per person and case; select a mark for the case file">
          <Scatter />
        </Card>
        <Card title="Persons and cases" hint="the same links as a table, strongest first">
          {links.length === 0 ? (
            <p className="small muted">No person is linked to a case at this step of the replay.</p>
          ) : (
            <LinkTable links={links} />
          )}
        </Card>
      </div>

      <div className="grid two" style={{ marginTop: 12 }}>
        <Card title="Person network" hint="who approves whose postings, who creates, posts or pays which vendor or customer">
          <Network />
        </Card>
        <Card title="Persons found against requests" hint="from the event log">
          <Curve />
        </Card>
      </div>
    </div>
  );
}
