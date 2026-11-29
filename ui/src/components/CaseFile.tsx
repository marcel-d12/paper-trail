// Case file per person: from the conclusion back to the record. One case of the person is shown in
// full (the one asked for, else the strongest): the conclusion, the proof chain with its sources,
// the open suspicion calculation, the auditor's decision and the amount formula; everything else
// recorded for it sits behind a disclosure. The person's other cases are a compact list.

import { useEffect, useRef, useState, type ReactNode } from "react";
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
  proofLabel,
} from "../lib/format";
import { suspicionCalc } from "../lib/calc";
import { personOfUser } from "../lib/model";
import type { ReplayLink } from "../lib/replay";
import { evidenceOfCase, firstStep, linksOfPerson, personsWithLinks, personsWithoutLinks, signalsOfCase } from "../lib/view";
import type { Evidence, ExonerationResult, Person, Signal } from "../types";
import {
  Card,
  Disclosure,
  Empty,
  NoCitation,
  ProofPips,
  RefChip,
  RefChips,
  SourceCite,
  SourceList,
  StatusBadge,
  StatusGlyph,
  StepLink,
  Suspicion,
  useShowMore,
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

/** How many source quotes a proof step shows before the rest is folded into ID chips. */
const STEP_QUOTES = 3;

/**
 * From the conclusion to the source: one node per proof step with the quotes it rests on. A cleared
 * link shows its clearing first and just as prominently; levels not reached are drawn open.
 */
function ProofChain({ link }: { link: ReplayLink }) {
  const { view } = useApp();
  const min = view.run.thresholds.accuse_min_proof_level;
  const steps = [...link.proof_steps].sort((x, y) => x.level - y.level);
  const cleared = link.status === "cleared";
  // What a clearing rests on: the refs the engine names, else the exoneration tests of the case that hold.
  const clearingSignals = (
    link.cleared_refs.length > 0
      ? link.cleared_refs.map((id) => view.index.signals.get(id) ?? null).filter((x): x is Signal => x !== null)
      : signalsOfCase(view, link.case_id).filter((signal) => signal.exoneration_test.result === "innocent_explanation_holds")
  ).slice(0, 2);
  const clearingEvidence = link.cleared_refs
    .map((id) => view.index.evidence.get(id) ?? null)
    .filter((x): x is Evidence => x !== null)
    .slice(0, STEP_QUOTES);
  const nextLevel = PROOF_LEVELS.find((p) => p.level === link.proof_level + 1);
  return (
    <div>
      <ol className="proofchain" aria-label={cleared ? "Why this person is cleared" : `Proof level ${link.proof_level} of 4, step by step`}>
        {cleared && (
          <li>
            <span className="lvl cleared" aria-hidden="true">
              ✓
            </span>
            <div className="lvl-name">Cleared</div>
            <div className="lvl-statement">{link.cleared_reason ?? "No reason is stated in the run file."}</div>
            {link.cleared_refs.length > 0 && (
              <div className="kv-inline" style={{ marginTop: 4 }}>
                <span>
                  Based on <RefChips ids={link.cleared_refs} />
                </span>
              </div>
            )}
            {clearingEvidence.length > 0 && (
              <div className="cites">
                {clearingEvidence.map((item) => (
                  <SourceCite key={item.evidence_id} source={item.source} original />
                ))}
              </div>
            )}
            {clearingSignals.map((signal) => (
              <div key={signal.signal_id} style={{ marginTop: 8 }}>
                <div className="small muted">
                  Exoneration test of <span className="mono">{signal.signal_id}</span>: {humanize(signal.exoneration_test.name)}
                </div>
                <SourceList sources={signal.exoneration_test.sources} original />
              </div>
            ))}
          </li>
        )}
        {steps.map((step, i) => {
          const items = step.evidence_ids.map((id) => view.index.evidence.get(id) ?? null).filter((x): x is Evidence => x !== null);
          const quoted = items.slice(0, STEP_QUOTES);
          const rest = [...items.slice(STEP_QUOTES).map((item) => item.evidence_id), ...step.signal_ids];
          return (
            <li key={i}>
              <span className="lvl" aria-hidden="true">
                {step.level}
              </span>
              <div className="lvl-name">
                Level {step.level} · {proofLabel(step.level)}
                {step.level === min && " · accusation threshold"}
              </div>
              <div className="lvl-statement">
                <span className="muted">Reached because: </span>
                {step.statement}
              </div>
              {quoted.length > 0 && (
                <div className="cites">
                  {quoted.map((item) => (
                    <SourceCite key={item.evidence_id} source={item.source} original />
                  ))}
                </div>
              )}
              {rest.length > 0 && (
                <div className="kv-inline" style={{ marginTop: 6 }}>
                  <span>
                    {items.length > STEP_QUOTES ? "Further sources: " : "Based on "}
                    <RefChips ids={rest} />
                  </span>
                </div>
              )}
            </li>
          );
        })}
        {!cleared && steps.length === 0 && (
          <li>
            <span className="lvl" aria-hidden="true">
              {link.proof_level}
            </span>
            <div className="lvl-name">
              Level {link.proof_level} · {proofLabel(link.proof_level)}
            </div>
            <div className="lvl-open">
              {link.proof_level === 0
                ? "A rule flagged entries this person appears on. That alone proves nothing: the person may only be doing their job."
                : "The run file states this level without its steps."}
            </div>
            {link.proof_evidence_ids.length > 0 && (
              <div className="kv-inline" style={{ marginTop: 6 }}>
                <span>
                  Evidence cited for this level: <RefChips ids={link.proof_evidence_ids} />
                </span>
              </div>
            )}
          </li>
        )}
        {!cleared && nextLevel && (
          <li>
            <span className="lvl open" aria-hidden="true">
              {nextLevel.level}
            </span>
            <div className="lvl-name">
              Level {nextLevel.level} · not reached{nextLevel.level <= min ? " · needed before an accusation" : ""}
            </div>
            <div className="lvl-open">{nextLevel.long}</div>
          </li>
        )}
      </ol>
      {link.proof_note !== null && (
        <p className="small" style={{ marginTop: 10 }}>
          <span className="muted">Engine's remark on this level: </span>
          {link.proof_note}
        </p>
      )}
    </div>
  );
}

/** The named factors of the suspicion in one line; the table below it shows every step. */
function FactorLine({ link }: { link: ReplayLink }) {
  const calc = suspicionCalc(link);
  return (
    <div className="factor-line" aria-label="Suspicion as named factors">
      <span className="factor">
        prior odds <span className="f-val">{fmtNum(calc.prior_odds, 6)}</span>
      </span>
      {calc.rows.map((row, i) => (
        <span key={i} className="factor-pair">
          <span className="factor-op" aria-hidden="true">
            ×
          </span>
          <span className="factor">
            {humanize(row.ratio.name)} <span className="f-val">{row.ratio.ratio === null ? "?" : fmtNum(row.ratio.ratio, 6)}</span>
          </span>
        </span>
      ))}
      <span className="factor-pair">
        <span className="factor-op" aria-hidden="true">
          →
        </span>
        <span className="factor result">
          suspicion <span className="f-val">{fmtPct(calc.engine_probability)}</span>
        </span>
      </span>
    </div>
  );
}

/** What an accusation would cite, assembled from the run file. Read only: nothing is sent from here. */
function AccusationDraft({ link }: { link: ReplayLink }) {
  const { view } = useApp();
  const person = view.index.persons.get(link.person_id) ?? null;
  const entries = [
    ...new Set(
      signalsOfCase(view, link.case_id)
        .flatMap((signal) => signal.sources.map((source) => source.transaction_id))
        .filter((id): id is string => id !== null),
    ),
  ];
  const documents = [
    ...new Set(
      link.proof_evidence_ids
        .map((id) => view.index.evidence.get(id) ?? null)
        .filter((x): x is Evidence => x !== null && x.source.source_type === "requested_document")
        .map((item) => item.source.id),
    ),
  ];
  const shownEntries = entries.slice(0, 8);
  return (
    <div className="draft" role="group" aria-label="Draft of the accusation, read only">
      <div className="draft-head">
        <span className="tag strong">Draft · read only</span>
        <strong>What an accusation would cite</strong>
      </div>
      <dl className="facts">
        <dt>Person</dt>
        <dd>
          {person ? `${person.name}, employee number ${person.employee_number}` : `${link.person_id} (no staff record in the run file)`}
        </dd>
        <dt>Ledger entries</dt>
        <dd>
          {entries.length === 0 ? (
            <span className="muted">none cited in the run file</span>
          ) : (
            <>
              <RefChips ids={shownEntries} />
              {entries.length > shownEntries.length && <span className="small muted"> and {entries.length - shownEntries.length} more</span>}
            </>
          )}
        </dd>
        <dt>Documents</dt>
        <dd>
          {documents.length === 0 ? (
            <span className="muted">no requested document among the cited evidence</span>
          ) : (
            <span className="chips">
              {documents.map((id) => (
                <span key={id} className="chip static">
                  {id}
                </span>
              ))}
            </span>
          )}
        </dd>
        <dt>Reasoning</dt>
        <dd>
          the {link.proof_steps.length === 0 ? "evidence chain" : `${link.proof_steps.length} proof steps`} above, each with its verbatim
          quote
        </dd>
      </dl>
      <p className="small muted" style={{ marginTop: 8 }}>
        Assembled from this run file. Nothing is sent from this screen: sending an accusation is the auditor's own step.
      </p>
    </div>
  );
}

/** The conclusion in one line, with the status glyph: proven, cleared, or suspicion only. */
function Verdict({ link }: { link: ReplayLink }) {
  const { view } = useApp();
  const p = link.posterior_probability;
  const min = view.run.thresholds;
  let title: string;
  let text: string;
  switch (link.status) {
    case "ready_to_accuse":
      title = `Proven to level ${link.proof_level} of 4: ${proofLabel(link.proof_level)}`;
      text = `Suspicion ${fmtPct(p)} and proof level ${link.proof_level} meet both thresholds (${fmtPct(min.accuse_min_probability)}, level ${min.accuse_min_proof_level}). Whether to accuse is the auditor's decision.`;
      break;
    case "accused":
      title = `An accusation is recorded: proof level ${link.proof_level} of 4`;
      text = `Suspicion ${fmtPct(p)}. The steps below show what the accusation rests on.`;
      break;
    case "cleared":
      title = "Checked and cleared";
      text = "The innocent explanation holds. The clearing and its source are the first step below.";
      break;
    case "candidate":
      title =
        link.proof_level === 0
          ? "Suspicion only: no document points at this person"
          : `Not proven: proof level ${link.proof_level} of 4, ${proofLabel(link.proof_level)}`;
      text = `Suspicion ${fmtPct(p)}. An accusation needs at least ${fmtPct(min.accuse_min_probability)} and proof level ${min.accuse_min_proof_level}; a name on a ledger line is not enough.`;
      break;
  }
  return (
    <div className={`verdict ${link.status}`}>
      <span className="v-glyph">
        <StatusGlyph status={link.status} size={26} />
      </span>
      <div>
        <div className="v-kicker">Conclusion</div>
        <div className="v-title">{title}</div>
        <p className="v-text">{text}</p>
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
          <strong>The engine cleared this person.</strong> The reason and its source are the first step of the chain above.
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

/** Every signal and evidence item of the case in the order of the event log. Built only when the disclosure is opened. */
function RecordedChain({ link }: { link: ReplayLink }) {
  const { view } = useApp();
  const chain = [
    ...signalsOfCase(view, link.case_id).map((signal) => ({ kind: "signal" as const, step: firstStep(view, signal.signal_id), signal })),
    ...evidenceOfCase(view, link.case_id).map((item) => ({ kind: "evidence" as const, step: firstStep(view, item.evidence_id), evidence: item })),
  ].sort((a, b) => a.step - b.step || (a.kind === b.kind ? 0 : a.kind === "signal" ? -1 : 1));
  if (chain.length === 0) return <p className="small muted">Nothing is recorded for this case at this step of the replay.</p>;
  return (
    <ol className="chain">
      {chain.map((item) =>
        item.kind === "signal" ? (
          <SignalItem key={item.signal.signal_id} signal={item.signal} linkUserId={link.user_id} />
        ) : (
          <EvidenceItem key={item.evidence.evidence_id} evidence={item.evidence} link={link} />
        ),
      )}
    </ol>
  );
}

function LinkSection({ link }: { link: ReplayLink }) {
  const { view, session, goToStep } = useApp();
  const { index, run } = view;
  const c = index.cases.get(link.case_id);
  const signals = signalsOfCase(view, link.case_id);
  const evidence = evidenceOfCase(view, link.case_id);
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
        <ProofPips level={link.proof_level} words />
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

      <Verdict link={link} />

      {c && (
        <p style={{ marginBottom: 16, maxWidth: "95ch" }}>
          {c.summary}{" "}
          <span className="small muted">
            (Engine summary under user ID <span className="mono">{link.user_id ?? "unknown"}</span>; it carries no citation of
            its own, its support is the chain below.)
          </span>
        </p>
      )}

      <div>
        <h4 className="sub-title">{link.status === "cleared" ? "From the clearing to its source" : "From the conclusion to the source"}</h4>
        <ProofChain link={link} />
        {link.status === "ready_to_accuse" && (
          <div style={{ marginTop: 18 }}>
            <AccusationDraft link={link} />
          </div>
        )}
      </div>

      {/* The suspicion steers which document is asked for next; the proof chain above is what an accusation rests on.
          Its open calculation therefore sits one click away and does not compete with the chain for the reader's eye. */}
      <div style={{ marginTop: 18 }}>
        <Disclosure
          title={
            <>
              Suspicion {fmtPct(link.posterior_probability)}: open calculation{" "}
              <span className="small muted">(it steers the next request and is never proof)</span>
            </>
          }
        >
          {() => (
            <>
              <FactorLine link={link} />
              <SuspicionCalculation link={link} />
            </>
          )}
        </Disclosure>
      </div>

      <div className="decision-box" style={{ marginTop: 20 }}>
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

      <div className="grid two" style={{ marginTop: 22 }}>
        <div>
          <h4 className="sub-title">Amount of the case</h4>
          {c ? <AmountFormula c={c} /> : <p className="small muted">The case is not in the run file.</p>}
        </div>
        <div>
          {c && c.standard_refs.length > 0 && (
            <>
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
            </>
          )}
        </div>
      </div>

      <div className="block" style={{ marginTop: 20 }}>
        <Disclosure
          title={`Everything recorded for this case · ${signals.length} signal${signals.length === 1 ? "" : "s"}, ${evidence.length} evidence item${evidence.length === 1 ? "" : "s"}`}
        >
          {() => <RecordedChain link={link} />}
        </Disclosure>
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
          {moving.slice(0, 3).map((n, i) => (
            <span key={n.index}>
              {i > 0 && ", "}
              <span className="mono">{n.request.transaction_id}</span> (expected gain {fmtNum(n.request.expected_gain)})
            </span>
          ))}
          {moving.length > 3 && <span className="muted"> and {moving.length - 3} more</span>}
          {" · "}
          <button type="button" className="linkish" onClick={() => goToTab("next")}>
            next request and why
          </button>
        </p>
      )}
    </Card>
  );
}

/** Which of the person's cases is open, and the way to the next one without scrolling to the list. */
function CaseSwitch({ links, position, onOpen }: { links: ReplayLink[]; position: number; onOpen: (caseId: string) => void }) {
  const toList = () => {
    const list = document.getElementById("person-cases");
    if (list && typeof list.scrollIntoView === "function") list.scrollIntoView({ block: "start", behavior: "auto" });
  };
  return (
    <div className="case-switch" role="group" aria-label="Which case of this person is open">
      <span>
        Case <strong>{position + 1}</strong> of <strong>{links.length}</strong> of this person, strongest first. One case is open at a
        time.
      </span>
      <span className="spacer" />
      <button type="button" className="btn small" disabled={position <= 0} onClick={() => onOpen(links[position - 1]!.case_id)}>
        ‹ Previous case
      </button>
      <button
        type="button"
        className="btn small"
        disabled={position >= links.length - 1}
        onClick={() => onOpen(links[position + 1]!.case_id)}
      >
        Next case ›
      </button>
      <button type="button" className="linkish" onClick={toList}>
        All {links.length} cases ↓
      </button>
    </div>
  );
}

/** How many cases of one person are listed before the rest is asked for. */
const CASES_LISTED = 25;

/** The person's cases in one compact table, strongest first. The open one is marked; selecting a row opens that case. */
function CasesOfPerson({ links, openCaseId, onOpen }: { links: ReplayLink[]; openCaseId: string; onOpen: (caseId: string) => void }) {
  const { view } = useApp();
  const { shown, more } = useShowMore(links.length, "cases", CASES_LISTED, 100);
  const listed = links.slice(0, shown);
  const open = links.find((link) => link.case_id === openCaseId);
  if (open && !listed.includes(open)) listed.push(open); // the open case is always in the list
  return (
    <Card
      id="person-cases"
      title={`All cases of this person (${links.length})`}
      hint="strongest first; the open case is shown in full above, select another to open it"
    >
      <div className="table-wrap">
        <table className="data case-list">
          <thead>
            <tr>
              <th>Case</th>
              <th>Title</th>
              <th>Status</th>
              <th className="r">Suspicion</th>
              <th>Proof level</th>
            </tr>
          </thead>
          <tbody>
            {listed.map((link) => {
              const c = view.index.cases.get(link.case_id);
              const current = link.case_id === openCaseId;
              return (
                <tr key={link.case_id} className={current ? "clickable current" : "clickable"} onClick={() => onOpen(link.case_id)}>
                  <td className="nowrap">
                    <button
                      type="button"
                      className="linkish mono"
                      aria-current={current ? "true" : undefined}
                      title={current ? "This case is open above" : `Open case ${link.case_id}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        onOpen(link.case_id);
                      }}
                    >
                      {link.case_id}
                    </button>
                  </td>
                  <td>
                    {c ? c.title : "case not in run file"} {current && <span className="tag strong">open</span>}
                  </td>
                  <td className="nowrap">
                    <StatusBadge status={link.status} />
                  </td>
                  <td className="r">
                    <Suspicion p={link.posterior_probability} />
                  </td>
                  <td className="nowrap">
                    <ProofPips level={link.proof_level} compact />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {more}
    </Card>
  );
}

export function CaseFile({ focus }: { focus: { caseId: string; nonce: number } | null }) {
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
  // One case is rendered in full: the one asked for, else the person's strongest link (the links are sorted
  // strongest first). A case that does not exist at this step of the replay falls back to the strongest.
  const asked = focus === null ? -1 : links.findIndex((link) => link.case_id === focus.caseId);
  const position = asked >= 0 ? asked : 0;
  const openLink = links[position] ?? null;
  const openCase = (caseId: string) => {
    if (personId !== null) openPerson(personId, caseId);
  };

  // A case asked for from inside the app (a row of the list, a link elsewhere) is brought into view. A page
  // opened by its address (nonce 0) stays at the top, with the person above the case.
  const openRef = useRef<HTMLDivElement>(null);
  const nonce = focus?.nonce ?? 0;
  useEffect(() => {
    if (nonce === 0) return;
    const element = openRef.current;
    if (!element || typeof element.scrollIntoView !== "function") return;
    const top = element.getBoundingClientRect().top;
    if (top < 0 || top > window.innerHeight / 2) element.scrollIntoView({ block: "start", behavior: "auto" });
  }, [nonce, personId]);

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
              {openLink === null ? (
                <Empty>No finding for this person at this step of the replay.</Empty>
              ) : (
                <>
                  <div className="open-case stack" ref={openRef}>
                    {links.length > 1 && <CaseSwitch links={links} position={position} onOpen={openCase} />}
                    <LinkSection key={openLink.case_id} link={openLink} />
                  </div>
                  {links.length > 1 && <CasesOfPerson links={links} openCaseId={openLink.case_id} onOpen={openCase} />}
                </>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
