// The auditor's decisions. "AI supports. Auditors decide."
//
// Two layers, kept apart on purpose:
//   - recorded decisions come from the run file (`auditor_decision` on evidence items and links,
//     placed in time by the event log);
//   - session decisions are made in this UI. They live in local state (and in the browser's local
//     storage), override the recorded ones for display, and can be exported as JSON.
// A session decision never changes an engine number: suspicion and proof level stay as the run
// file states them, and the UI marks where a decision contradicts what the engine relied on.

import type { Decision, Run, Verdict } from "../types";
import { linkKey, replay, type ReplayLink, type ReplayState } from "./replay";

/** `open` withdraws a recorded decision for this session. */
export type SessionVerdict = Verdict | "open";

export interface SessionDecision {
  verdict: SessionVerdict;
  by: string;
  ts: string;
  note: string | null;
}

export type SessionDecisions = Record<string, SessionDecision>;

export interface EffectiveDecision extends Decision {
  origin: "run_file" | "session";
}

export function evidenceDecisionKey(evidenceId: string): string {
  return `evidence:${evidenceId}`;
}

export function linkDecisionKey(personId: string, caseId: string): string {
  return `link:${linkKey(personId, caseId)}`;
}

function effective(session: SessionDecision | undefined, recorded: Decision | null): EffectiveDecision | null {
  if (session) {
    if (session.verdict === "open") return null;
    return { verdict: session.verdict, by: session.by, ts: session.ts, note: session.note, origin: "session" };
  }
  return recorded ? { ...recorded, origin: "run_file" } : null;
}

export function evidenceDecision(
  session: SessionDecisions,
  state: ReplayState,
  evidenceId: string,
): EffectiveDecision | null {
  return effective(session[evidenceDecisionKey(evidenceId)], state.evidence_decisions.get(evidenceId) ?? null);
}

export function linkDecision(session: SessionDecisions, link: ReplayLink): EffectiveDecision | null {
  return effective(session[linkDecisionKey(link.person_id, link.case_id)], link.auditor_decision);
}

/** Local-storage key: decisions belong to one run of one dataset. */
export function storageKey(run: Run): string {
  return `paper-trail:decisions:${run.dataset.name}:${run.dataset.generated_at}`;
}

export function loadSessionDecisions(run: Run): SessionDecisions {
  try {
    const raw = window.localStorage.getItem(storageKey(run));
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const out: SessionDecisions = {};
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      const v = value as Partial<SessionDecision> | null;
      if (
        v &&
        (v.verdict === "accepted" || v.verdict === "rejected" || v.verdict === "open") &&
        typeof v.by === "string" &&
        typeof v.ts === "string"
      ) {
        out[key] = { verdict: v.verdict, by: v.by, ts: v.ts, note: typeof v.note === "string" ? v.note : null };
      }
    }
    return out;
  } catch {
    return {};
  }
}

export function saveSessionDecisions(run: Run, decisions: SessionDecisions): void {
  try {
    if (Object.keys(decisions).length === 0) window.localStorage.removeItem(storageKey(run));
    else window.localStorage.setItem(storageKey(run), JSON.stringify(decisions));
  } catch {
    // Storage can be unavailable (private window, blocked site data); the decisions stay in memory.
  }
}

export interface ExportedDecision {
  target: "evidence" | "person_case_link";
  evidence_id: string | null;
  person_id: string | null;
  case_id: string | null;
  verdict: Verdict | "open";
  by: string;
  ts: string;
  note: string | null;
  origin: "run_file" | "session";
  /** The decision recorded in the run file, if the session decision replaces one. */
  replaces: Decision | null;
}

export interface DecisionExport {
  kind: "paper-trail-auditor-decisions";
  contract_version: string;
  dataset: Run["dataset"];
  exported_at: string;
  decisions: ExportedDecision[];
}

/** All decisions as they stand at the end of the run: recorded ones plus this session's. */
export function exportDecisions(run: Run, session: SessionDecisions, exportedAt: string): DecisionExport {
  const state = replay(run, run.events.length);
  const decisions: ExportedDecision[] = [];
  const push = (
    target: ExportedDecision["target"],
    ids: Pick<ExportedDecision, "evidence_id" | "person_id" | "case_id">,
    sessionDecision: SessionDecision | undefined,
    recorded: Decision | null,
  ) => {
    if (sessionDecision) {
      decisions.push({ target, ...ids, ...sessionDecision, origin: "session", replaces: recorded });
    } else if (recorded) {
      decisions.push({ target, ...ids, ...recorded, origin: "run_file", replaces: null });
    }
  };
  for (const evidence of run.evidence) {
    push(
      "evidence",
      { evidence_id: evidence.evidence_id, person_id: null, case_id: evidence.case_id },
      session[evidenceDecisionKey(evidence.evidence_id)],
      state.evidence_decisions.get(evidence.evidence_id) ?? evidence.auditor_decision,
    );
  }
  for (const link of run.person_case_links) {
    push(
      "person_case_link",
      { evidence_id: null, person_id: link.person_id, case_id: link.case_id },
      session[linkDecisionKey(link.person_id, link.case_id)],
      link.auditor_decision,
    );
  }
  return {
    kind: "paper-trail-auditor-decisions",
    contract_version: run.contract_version,
    dataset: run.dataset,
    exported_at: exportedAt,
    decisions,
  };
}
