// The source panel: where a statement comes from. It shows one citation in full (file or document
// ID, locator, verbatim quote), every other statement that cites the same place, and the request
// history of the transaction. It also resolves the IDs used in the event log (signal, evidence,
// transaction) and the relations behind an edge of the network.

import { useApp, type PanelTarget } from "../app-context";
import { evidenceDecision } from "../lib/decisions";
import {
  EVIDENCE_KIND_LABEL,
  LEDGER_EVENT_LABEL,
  SOURCE_TYPE_LABEL,
  VERIFICATION_LABEL,
  fmtTs,
  humanize,
  label,
  plural,
  sourceKey,
} from "../lib/format";
import { personOfUser, resolveRef, type Citation } from "../lib/model";
import { ledgerDetails } from "../lib/report";
import { firstStep, isVisible } from "../lib/view";
import type { Source } from "../types";
import { NoCitation, OriginalLink, PersonLink, Quote, RefChip, SourceCite, SourceList, StepLink } from "./bits";
import { ExonerationResultLabel } from "./CaseFile";

const ROLE_LABEL: Record<Citation["role"], string> = {
  materiality: "Materiality",
  person_record: "Staff record",
  user_mapping: "User ID mapping",
  signal: "Signal",
  exoneration_test: "Exoneration test",
  evidence: "Evidence",
  amount_term: "Amount term",
  relation: "Relation",
};

function whereToFind(source: Source): string {
  const at = `${source.locator.unit} ${source.locator.value}`;
  switch (source.source_type) {
    case "free_file":
      return `Free file in the dataset folder: ${source.id}, ${at}.`;
    case "requested_document":
      return `Requested document ${source.id}, ${at}${source.transaction_id ? `, received for transaction ${source.transaction_id}` : ""}.`;
    case "ledger":
      return `Ledger table ${source.id}, ${at}.`;
    default:
      return `${source.id}, ${at}.`;
  }
}

function CitationList({ citations, title }: { citations: Citation[]; title: string }) {
  const { view } = useApp();
  return (
    <div className="block">
      <h4 className="sub-title">
        {title} ({citations.length})
      </h4>
      {citations.length === 0 ? (
        <p className="small muted">No statement in the run file cites this.</p>
      ) : (
        <ul className="used-by">
          {citations.map((c, i) => {
            const later = c.step_ref !== null && !isVisible(view, c.step_ref);
            return (
              <li key={i}>
                <div className="kv-inline" style={{ marginBottom: 2 }}>
                  <span className="tag">{ROLE_LABEL[c.role]}</span>
                  {c.role === "signal" || c.role === "exoneration_test" || c.role === "evidence" ? (
                    <RefChip id={c.item_id} />
                  ) : (
                    <span className="mono">{c.item_id}</span>
                  )}
                  {c.case_id !== null && <span className="mono">{c.case_id}</span>}
                  {later && <span className="small">appears at step {firstStep(view, c.step_ref!)}</span>}
                </div>
                <div>{c.statement}</div>
                {c.person_id !== null && (
                  <div className="small">
                    Case file: <PersonLink personId={c.person_id} caseId={c.case_id ?? undefined} />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function RequestHistory({ transactionId }: { transactionId: string }) {
  const { view } = useApp();
  const all = view.run.request_ledger.filter((e) => "transaction_id" in e && e.transaction_id === transactionId);
  const visible = view.state.ledger.filter(({ entry }) => "transaction_id" in entry && entry.transaction_id === transactionId);
  return (
    <div className="block">
      <h4 className="sub-title">
        Request history of <span className="mono">{transactionId}</span>
      </h4>
      {all.length === 0 ? (
        <p className="small muted">This transaction ID is not in the request ledger: no document was requested for it.</p>
      ) : visible.length === 0 ? (
        <p className="small muted">Requested later in the log; not yet at step {view.state.step}.</p>
      ) : (
        <ul className="used-by">
          {visible.map(({ entry, index }) => (
            <li key={index}>
              <div className="kv-inline" style={{ marginBottom: 2 }}>
                <strong>{label(LEDGER_EVENT_LABEL, entry.event)}</strong>
                <span>{fmtTs(entry.ts)}</span>
                <span>ledger line {index + 1}</span>
              </div>
              <div>{ledgerDetails(entry)}</div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function SourceDetail({ source }: { source: Source }) {
  const { view, openRef } = useApp();
  const citations = view.index.citations.get(sourceKey(source)) ?? [];
  const evidenceHere = citations.filter((c) => c.role === "evidence").map((c) => view.index.evidence.get(c.item_id));
  return (
    <>
      <div className="block">
        <dl className="facts">
          <dt>Type</dt>
          <dd>{label(SOURCE_TYPE_LABEL, source.source_type)}</dd>
          <dt>{source.source_type === "requested_document" ? "Document ID" : source.source_type === "ledger" ? "Table" : "File"}</dt>
          <dd className="mono" style={{ overflowWrap: "anywhere" }}>
            {source.id}
          </dd>
          <dt>Location</dt>
          <dd>
            {source.locator.unit} <strong className="mono">{source.locator.value}</strong>
          </dd>
          <dt>Transaction</dt>
          <dd>
            {source.transaction_id === null ? (
              <span className="muted">none</span>
            ) : (
              <button type="button" className="chip" onClick={() => openRef(source.transaction_id!)}>
                {source.transaction_id}
              </button>
            )}
          </dd>
        </dl>
      </div>
      <div className="block">
        <h4 className="sub-title">Verbatim quote</h4>
        <div className="big-quote">
          <Quote text={source.quote} />
        </div>
        <p className="small muted" style={{ marginTop: 6 }}>
          Copied from the source by code, not typed by a model. {whereToFind(source)} The run file carries the quote, not
          the document itself.
        </p>
        <OriginalLink source={source} />
        {evidenceHere.map(
          (e) =>
            e && (
              <p className="small" key={e.evidence_id} style={{ marginTop: 6 }}>
                As evidence <span className="mono">{e.evidence_id}</span>: {label(VERIFICATION_LABEL, e.verification.method)};{" "}
                <strong>{e.verification.usable ? "usable as proof" : "not usable as proof"}</strong>.
              </p>
            ),
        )}
      </div>
      <CitationList citations={citations} title="Statements citing this place" />
      {source.transaction_id !== null && <RequestHistory transactionId={source.transaction_id} />}
    </>
  );
}

function RefDetail({ id }: { id: string }) {
  const { view, session } = useApp();
  const resolved = resolveRef(view.index, id);
  switch (resolved.kind) {
    case "signal": {
      const s = resolved.signal;
      const c = view.index.cases.get(s.case_id);
      return (
        <>
          <div className="block">
            <p style={{ fontWeight: 600 }}>{s.statement}</p>
            <dl className="facts" style={{ marginTop: 8 }}>
              <dt>Rule</dt>
              <dd>{humanize(s.rule)}</dd>
              <dt>Case</dt>
              <dd>
                <span className="mono">{s.case_id}</span> {c ? `· ${c.title}` : "(not in run file)"}
              </dd>
              <dt>User IDs</dt>
              <dd>
                {s.user_ids.length === 0
                  ? "none"
                  : s.user_ids.map((userId, i) => {
                      const person = personOfUser(view.index, userId);
                      return (
                        <span key={`${userId}-${i}`}>
                          {i > 0 && ", "}
                          <span className="mono">{userId}</span>{" "}
                          {person ? (
                            <>
                              (<PersonLink personId={person.person_id} caseId={s.case_id} />)
                            </>
                          ) : (
                            "(no person mapped)"
                          )}
                        </span>
                      );
                    })}
              </dd>
              <dt>In the replay</dt>
              <dd>
                <StepLink id={s.signal_id} />
              </dd>
            </dl>
          </div>
          <div className="block">
            <h4 className="sub-title">Sources of the signal</h4>
            <SourceList sources={s.sources} />
          </div>
          <div className="block">
            <h4 className="sub-title">Exoneration test: {humanize(s.exoneration_test.name)}</h4>
            <ExonerationResultLabel result={s.exoneration_test.result} />
            <p style={{ marginTop: 4 }}>{s.exoneration_test.reason}</p>
            <SourceList sources={s.exoneration_test.sources} />
          </div>
        </>
      );
    }
    case "evidence": {
      const e = resolved.evidence;
      const c = view.index.cases.get(e.case_id);
      const person = personOfUser(view.index, e.points_to_user_id);
      const decision = evidenceDecision(session, view.state, e.evidence_id);
      return (
        <>
          <div className="block">
            <p style={{ fontWeight: 600 }}>{e.statement}</p>
            <dl className="facts" style={{ marginTop: 8 }}>
              <dt>Kind</dt>
              <dd>{label(EVIDENCE_KIND_LABEL, e.kind)}</dd>
              <dt>Case</dt>
              <dd>
                <span className="mono">{e.case_id}</span> {c ? `· ${c.title}` : "(not in run file)"}
              </dd>
              <dt>Points to</dt>
              <dd>
                {e.points_to_user_id === null ? (
                  "no user ID"
                ) : (
                  <>
                    <span className="mono">{e.points_to_user_id}</span>{" "}
                    {person ? (
                      <>
                        (<PersonLink personId={person.person_id} caseId={e.case_id} />)
                      </>
                    ) : (
                      "(no person mapped)"
                    )}
                  </>
                )}
              </dd>
              <dt>Verification</dt>
              <dd>
                {label(VERIFICATION_LABEL, e.verification.method)}; <strong>{e.verification.usable ? "usable as proof" : "not usable as proof"}</strong>
              </dd>
              <dt>Auditor</dt>
              <dd>
                {decision
                  ? `${decision.verdict} by ${decision.by}, ${fmtTs(decision.ts)} (${decision.origin === "session" ? "this session" : "run file"})`
                  : "open"}
              </dd>
              <dt>In the replay</dt>
              <dd>
                <StepLink id={e.evidence_id} />
              </dd>
            </dl>
          </div>
          <div className="block">
            <h4 className="sub-title">Source</h4>
            <SourceCite source={e.source} />
          </div>
        </>
      );
    }
    case "transaction": {
      const citations = view.index.citationsByTransaction.get(id) ?? [];
      const proposals = view.run.next_requests.filter((r) => r.transaction_id === id);
      return (
        <>
          <RequestHistory transactionId={id} />
          {proposals.map((r, i) => (
            <div className="block" key={i}>
              <h4 className="sub-title">Proposed as a next request</h4>
              <p>
                <strong>{r.reason}</strong>
              </p>
              <p className="small">Expected: {r.expected}</p>
            </div>
          ))}
          <CitationList citations={citations} title="Statements citing this transaction" />
        </>
      );
    }
    case "unknown":
      return (
        <div className="block">
          <p className="check bad">
            <span aria-hidden="true">✗ </span>
            The ID {id} resolves to no signal, evidence item or transaction in the run file. Only IDs that resolve may be
            cited.
          </p>
        </div>
      );
  }
}

function RelationDetail({ target }: { target: Extract<PanelTarget, { kind: "relation" }> }) {
  const { view } = useApp();
  const relations = view.run.relations.filter(
    (r) => r.from_user_id === target.from_user_id && r.to_type === target.to_type && r.to_id === target.to_id,
  );
  const person = personOfUser(view.index, target.from_user_id);
  const self = target.to_type === "user" && target.to_id === target.from_user_id;
  return (
    <>
      <div className="block">
        <dl className="facts">
          <dt>Acting user</dt>
          <dd>
            <span className="mono">{target.from_user_id}</span>{" "}
            {person ? (
              <>
                (<PersonLink personId={person.person_id} />)
              </>
            ) : (
              "(no person mapped)"
            )}
          </dd>
          <dt>Acted on</dt>
          <dd>
            {target.to_type} <span className="mono">{target.to_id}</span> {self && <span className="tag strong">self</span>}
          </dd>
        </dl>
        {self && <p className="small" style={{ marginTop: 6 }}>The user acts on the own user ID, for example by approving the own postings.</p>}
      </div>
      <div className="block">
        <h4 className="sub-title">{plural(relations.length, "relation")}</h4>
        <ul className="used-by">
          {relations.map((r, i) => (
            <li key={i}>
              <div style={{ marginBottom: 4 }}>
                <strong>{humanize(r.kind)}</strong>, {plural(r.count, "time")}
              </div>
              {r.source ? <SourceCite source={r.source} /> : <NoCitation what="Relation" />}
            </li>
          ))}
        </ul>
      </div>
    </>
  );
}

function titleOf(target: PanelTarget): string {
  switch (target.kind) {
    case "source":
      return "Source";
    case "relation":
      return "Relations";
    case "ref":
      return target.id;
  }
}

export function SourcePanel({
  stack,
  onBack,
  onClose,
}: {
  stack: PanelTarget[];
  onBack: () => void;
  onClose: () => void;
}) {
  const { view } = useApp();
  const target = stack[stack.length - 1];
  if (!target) return null;
  const refKind = target.kind === "ref" ? resolveRef(view.index, target.id).kind : null;
  const heading =
    refKind === "signal" ? "Signal" : refKind === "evidence" ? "Evidence" : refKind === "transaction" ? "Transaction" : refKind === "unknown" ? "Unresolved ID" : null;
  return (
    <aside className="panel" aria-label="Source panel">
      <div className="panel-head">
        {stack.length > 1 && (
          <button type="button" className="btn small" onClick={onBack} title="Back to the previous item">
            ‹ Back
          </button>
        )}
        <h2>
          {heading ? (
            <>
              {heading} <span className="mono">{titleOf(target)}</span>
            </>
          ) : (
            titleOf(target)
          )}
        </h2>
        <button type="button" className="btn small" onClick={onClose} aria-label="Close the source panel" title="Close (Esc)">
          Close
        </button>
      </div>
      <div className="panel-body">
        {target.kind === "source" && <SourceDetail source={target.source} />}
        {target.kind === "ref" && <RefDetail id={target.id} />}
        {target.kind === "relation" && <RelationDetail target={target} />}
      </div>
    </aside>
  );
}
