// Overview: who stands where (suspicion against proof level), the person network, and the
// persons-found curve. Everything shown is the replayed state at the current step.

import { useState } from "react";
import { useApp } from "../app-context";
import { evidenceDecision, linkDecision } from "../lib/decisions";
import { STATUS_LABEL, fmtAmount, fmtNum, fmtPct, plural, proofLabel } from "../lib/format";
import type { ReplayLink } from "../lib/replay";
import { compareLinks, evidenceOfCase, requestBudget, statusCounts } from "../lib/view";
import type { LinkStatus } from "../types";
import { Card, PersonLink, ProofPips, RefChip, SourceCite, StatusBadge, StatusGlyph, Suspicion } from "./bits";
import { Curve } from "./Curve";
import { Network } from "./Network";
import { GainFormula } from "./NextRequests";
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

/** Rows shown in the overview table at first, and added by each "show more". */
const LINK_ROWS = 40;
const MORE_LINK_ROWS = 200;

export function LinkTable({ links: allLinks }: { links: ReplayLink[] }) {
  const { view, openPerson, selectedPersonId } = useApp();
  const [limit, setLimit] = useState(LINK_ROWS);
  const links = allLinks.slice(0, limit);
  return (
    <div className="table-wrap">
      {allLinks.length > LINK_ROWS && (
        <p className="small muted" style={{ marginBottom: 6 }}>
          The {links.length} strongest of {allLinks.length} links are listed.{" "}
          {links.length < allLinks.length ? (
            <button type="button" className="linkish" onClick={() => setLimit(limit + MORE_LINK_ROWS)}>
              Show {Math.min(MORE_LINK_ROWS, allLinks.length - links.length)} more
            </button>
          ) : (
            <button type="button" className="linkish" onClick={() => setLimit(LINK_ROWS)}>
              Show fewer
            </button>
          )}
        </p>
      )}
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

/** The engine's first proposal, in short; the full list is on its own tab. */
function NextRequestTeaser() {
  const { view, goToTab, goToStep } = useApp();
  const first = view.state.next_requests[0];
  const total = view.run.next_requests.length;
  if (!first) {
    return (
      <p className="small muted">
        {total === 0 ? (
          "The run file proposes no further request: the engine has stopped."
        ) : (
          <>
            {plural(total, "proposal")} recorded for the end of the run, not visible at step {view.state.step}.{" "}
            <button type="button" className="linkish" onClick={() => goToStep(view.state.total)}>
              Go to the last step
            </button>
          </>
        )}
      </p>
    );
  }
  const r = first.request;
  return (
    <div>
      <dl className="facts">
        <dt>Request</dt>
        <dd>
          <RefChip id={r.transaction_id} />
        </dd>
        <dt>Why</dt>
        <dd>
          <strong>{r.reason}</strong>
        </dd>
        <dt>Expected</dt>
        <dd>{r.expected}</dd>
        <dt>Gain, cost</dt>
        <dd>
          expected gain <GainFormula request={r} /> for cost <span className="num">{fmtNum(r.cost)}</span>
          {r.below_stop_line && (
            <>
              {" "}
              <span className="tag strong" title="Expected persons are below the engine's stop value.">
                below the stop line
              </span>
            </>
          )}
        </dd>
        <dt>Would move</dt>
        <dd>
          {r.moves_person_ids.length === 0
            ? "no person named"
            : [...new Set(r.moves_person_ids)].map((id, i) => (
                <span key={id}>
                  {i > 0 && ", "}
                  <PersonLink personId={id} />
                </span>
              ))}
        </dd>
      </dl>
      <p className="small muted" style={{ marginTop: 8 }}>
        A proposal only: the auditor approves each request before it is sent.{" "}
        <button type="button" className="linkish" onClick={() => goToTab("next")}>
          {total > 1 ? `All ${total} proposals` : "Next request and why"}
        </button>
      </p>
    </div>
  );
}

export function Overview() {
  const { view, session, goToTab, openPerson } = useApp();
  const { run } = view;
  const counts = statusCounts(view);
  const budget = requestBudget(view);
  const links = [...view.links].sort(compareLinks);
  const personsLinked = new Set(view.links.map((l) => l.person_id)).size;
  const m = run.materiality;
  // What waits for the auditor: proposals to accuse without a conclusion, evidence without a decision.
  const awaiting = view.links.filter((l) => l.status === "ready_to_accuse" && linkDecision(session, l) === null);
  const linkedCases = new Set(view.links.map((l) => l.case_id));
  const openEvidence = run.evidence.filter(
    (e) => linkedCases.has(e.case_id) && view.state.visible.has(e.evidence_id) && evidenceDecision(session, view.state, e.evidence_id) === null,
  ).length;

  // The three numbers the page opens on. A person is proven when both thresholds are met (ready to
  // accuse or accused); a case is cleared when every link in it is cleared.
  const proven = new Set(view.links.filter((l) => l.status === "ready_to_accuse" || l.status === "accused").map((l) => l.person_id)).size;
  const linksByCase = new Map<string, ReplayLink[]>();
  for (const link of view.links) {
    const list = linksByCase.get(link.case_id);
    if (list) list.push(link);
    else linksByCase.set(link.case_id, [link]);
  }
  const clearedCases = [...linksByCase.values()].filter((list) => list.every((l) => l.status === "cleared"));
  const clearedWithoutReason = clearedCases.filter((list) => list.some((l) => l.cleared_reason === null)).length;
  const usedShare = budget.cap > 0 ? Math.min(100, (budget.counted.length / budget.cap) * 100) : 0;

  return (
    <div>
      <h2 className="sr-only">Overview</h2>
      <section className="hero" aria-label="The state of the investigation">
        <div className="hero-eyebrow">
          The investigation at step {view.state.step} of {view.state.total}
        </div>
        <div className="hero-stats">
          <div className="hero-stat">
            <div className="figure-big">
              {proven}
              <span className="of">of {personsLinked}</span>
            </div>
            <div className="what">{proven === 1 ? "person proven" : "persons proven"}</div>
            <div className="detail">
              of the persons with a finding. Proven means suspicion of at least {fmtPct(run.thresholds.accuse_min_probability)} and
              proof level {run.thresholds.accuse_min_proof_level} or higher ({proofLabel(run.thresholds.accuse_min_proof_level)}).
            </div>
          </div>
          <div className="hero-stat">
            <div className="figure-big">
              {budget.counted.length}
              <span className="of">of {budget.cap}</span>
            </div>
            <div className="what">{budget.counted.length === 1 ? "unit used" : "units used"}</div>
            <div className="meter" role="img" aria-label={`${budget.counted.length} of ${budget.cap} requests used`}>
              <span style={{ width: `${usedShare}%` }} />
            </div>
            <div className="detail">
              {budget.sent} sent − {budget.voided} voided; every document request costs one unit.{" "}
              <button type="button" className="linkish" onClick={() => goToTab("ledger")}>
                Request ledger
              </button>
            </div>
          </div>
          <div className="hero-stat">
            <div className="figure-big">{clearedCases.length}</div>
            <div className="what">{clearedCases.length === 1 ? "case cleared" : "cases cleared"}</div>
            <div className="detail">
              {clearedWithoutReason === 0
                ? "checked and set aside, each with its reason."
                : `checked and set aside; ${clearedWithoutReason} without a stated reason.`}{" "}
              <button type="button" className="linkish" onClick={() => goToTab("cleared")}>
                Cleared and errors
              </button>
            </div>
          </div>
        </div>
        <div className="hero-gates">
          <span className="gate-pill">
            <span className="n">1</span> spend a request
          </span>
          <span className="gate-pill">
            <span className="n">2</span> accuse a person
          </span>
          <span>
            The auditor decides at these two gates. <strong>Everything else is prepared with its sources and its calculation.</strong>
          </span>
        </div>
      </section>

      <div className="tiles">
        <div className="tile attention">
          <div className="label">Waiting for the auditor's decision</div>
          <div className="value">
            {awaiting.length} <span className="of">ready to accuse, undecided</span>
          </div>
          <div className="sub">
            {plural(openEvidence, "evidence item")} without a decision
            {awaiting[0] && (
              <>
                {" · "}
                <button type="button" className="linkish" onClick={() => openPerson(awaiting[0]!.person_id, awaiting[0]!.case_id)}>
                  open the first
                </button>
              </>
            )}
          </div>
        </div>
        <div className="tile">
          <div className="label">Status of the links</div>
          <div style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "3px 10px", marginTop: 6 }}>
            {TILE_STATUSES.map((status) => (
              <span key={status} style={{ display: "contents" }}>
                <strong className="num" style={{ textAlign: "right" }}>
                  {counts[status]}
                </strong>
                <span className="badge plain" style={{ fontWeight: 500 }}>
                  <StatusGlyph status={status} /> {STATUS_LABEL[status]}
                </span>
              </span>
            ))}
          </div>
          <div className="sub">
            {plural(view.links.length, "person-case link")} at this step, {personsLinked} of {run.persons.length} persons in the staff
            records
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
        <div className="stack" style={{ minWidth: 0 }}>
          <Card title="Persons found against requests" hint="from the event log">
            <Curve />
          </Card>
          <Card title="Next request and why" hint="the engine's first proposal">
            <NextRequestTeaser />
          </Card>
        </div>
      </div>

      <Card title="Persons and cases" hint="the same links as a table, strongest first; select a row for the case file">
        {links.length === 0 ? (
          <p className="small muted">No person is linked to a case at this step of the replay.</p>
        ) : (
          <LinkTable links={links} />
        )}
      </Card>

      <Card title="Person network" hint="who approves whose postings, who creates, posts or pays which vendor or customer">
        <Network />
      </Card>
    </div>
  );
}
