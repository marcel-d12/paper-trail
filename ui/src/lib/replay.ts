// Pure replay of the engine's event log (CONTRACT.md, "events is the replay log").
//
// The state shown in the UI is always `replay(run, n)`: the first n events applied, in `seq` order.
// Rules, as the contract states them:
//   - a person-case link exists from the first event naming its person and case; it starts at the
//     prior (prior_odds / (1 + prior_odds)), proof level 0, status `candidate`;
//   - `probability_changed` and `proof_level_changed` set the value to `to` (`from` must equal the
//     value before);
//   - `person_cleared` / `person_accused` set the status; `ready_to_accuse` is derived from the two
//     thresholds;
//   - any other item is visible from the first event whose `refs` contain its ID.
//
// Events carry neither the prior odds, the user ID nor the ratio values, so those are looked up on
// the final `person_case_links` entry. Nothing here computes a probability: the posterior shown is
// the `to` of the last `probability_changed` event.

import type {
  Decision,
  LinkStatus,
  NextRequest,
  PersonCaseLink,
  ProofStep,
  RequestLedgerEntry,
  Run,
  RunEvent,
  Verdict,
} from "../types";

/** Tolerance when comparing probabilities: the engine rounds them to four decimals. */
export const PROBABILITY_TOLERANCE = 1e-4;

export interface ReplayRatio {
  name: string;
  /** Ratio from the final link; null if the final link names no (further) ratio of this name. */
  ratio: number | null;
  signal_id: string | null;
  evidence_id: string | null;
  /** `refs` of the probability_changed event: what it cites (a signal, evidence, or the request behind it). */
  refs: string[];
  /** Probability before and after, as the event states them. Null for a link no event names. */
  from: number | null;
  to: number | null;
  seq: number | null;
  /** 1-based step at which this ratio was applied. */
  step: number | null;
}

export interface ReplayLink {
  person_id: string;
  case_id: string;
  /** From the final link (events carry no user ID); null if the run file has no such link. */
  user_id: string | null;
  prior_odds: number | null;
  prior_probability: number | null;
  ratios: ReplayRatio[];
  /** `to` of the last probability_changed event, else the prior. Null if neither is known. */
  posterior_probability: number | null;
  proof_level: number;
  proof_evidence_ids: string[];
  /** The run file's proof steps up to the level reached at this step (empty if the file has none). */
  proof_steps: ProofStep[];
  /** The run file's remark on the proof level, shown once that level is reached. */
  proof_note: string | null;
  status: LinkStatus;
  cleared_reason: string | null;
  /** `refs` of the person_cleared event: what the clearing was based on. */
  cleared_refs: string[];
  auditor_decision: Decision | null;
  /** 1-based step of the event that created the link, and of the last event that named it. */
  first_step: number;
  last_step: number;
  /**
   * False for a link that is listed in person_case_links although no event names it. Such a link
   * is not part of the replay; `linksOutsideLog` adds it at the last step, marked.
   */
  in_event_log: boolean;
}

export interface VisibleLedgerEntry {
  entry: RequestLedgerEntry;
  /** Index in `request_ledger`. */
  index: number;
  /** False if no event ties this line to a step (it is then shown at the last step only). */
  linked: boolean;
}

export interface VisibleNextRequest {
  request: NextRequest;
  index: number;
  linked: boolean;
}

export interface ReplayState {
  /** Number of events applied (0 = before the first event). */
  step: number;
  total: number;
  /** The last applied event, or null at step 0. */
  current: RunEvent | null;
  links: ReplayLink[];
  /** IDs (signals, evidence, transactions) referenced by the applied events, plus items no event references. */
  visible: Set<string>;
  /** Auditor decisions on evidence items recorded in the event log so far. */
  evidence_decisions: Map<string, Decision>;
  ledger: VisibleLedgerEntry[];
  next_requests: VisibleNextRequest[];
  /** Places where the log contradicts itself or the run file (never thrown, always shown). */
  warnings: string[];
}

/** Everything about a run that does not depend on the step. Built once per run. */
export interface Prepared {
  run: Run;
  events: RunEvent[];
  finalLinks: Map<string, PersonCaseLink>;
  /** 1-based step at which an ID first appears in `refs`. */
  firstStepOfRef: Map<string, number>;
  /** Signal and evidence IDs that no event references: they have no step and are always shown. */
  unreferenced: Set<string>;
  /** Per ledger line: the step from which it is visible, or null if no event ties it to a step. */
  ledgerSteps: (number | null)[];
  /** Per next request: the step from which it is visible, or null (shown at the last step only). */
  nextRequestSteps: (number | null)[];
  /** Per link key and evidence ID: the step from which the item counts towards the proof level. */
  proofSteps: Map<string, Map<string, number>>;
  /** Evidence IDs and link keys for which the log holds an `auditor_decision` event. */
  decidedEvidence: Set<string>;
  decidedLinks: Set<string>;
  warnings: string[];
}

export function linkKey(personId: string, caseId: string): string {
  return JSON.stringify([personId, caseId]);
}

const preparedCache = new WeakMap<Run, Prepared>();

export function prepare(run: Run): Prepared {
  const cached = preparedCache.get(run);
  if (cached) return cached;

  const warnings: string[] = [];
  // Sort by seq; equal seq keeps file order (Array.prototype.sort is stable).
  const events = [...run.events].sort((a, b) => a.seq - b.seq);
  for (let i = 1; i < events.length; i++) {
    if (events[i]!.seq === events[i - 1]!.seq) {
      warnings.push(`Two events share seq ${events[i]!.seq}; they are replayed in file order.`);
    }
  }

  const finalLinks = new Map<string, PersonCaseLink>();
  for (const link of run.person_case_links) finalLinks.set(linkKey(link.person_id, link.case_id), link);

  const firstStepOfRef = new Map<string, number>();
  const firstRequestMade = new Map<string, number>();
  const firstNonProposal = new Map<string, number>();
  const firstAccused = new Map<string, number>();
  events.forEach((event, i) => {
    const step = i + 1;
    for (const ref of event.refs) {
      if (!firstStepOfRef.has(ref)) firstStepOfRef.set(ref, step);
      if (event.type === "request_made" && !firstRequestMade.has(ref)) firstRequestMade.set(ref, step);
      if (event.type !== "request_proposed" && !firstNonProposal.has(ref)) firstNonProposal.set(ref, step);
    }
    if (event.type === "person_accused" && event.person_id !== null && !firstAccused.has(event.person_id)) {
      firstAccused.set(event.person_id, step);
    }
  });

  const unreferenced = new Set<string>();
  for (const s of run.signals) if (!firstStepOfRef.has(s.signal_id)) unreferenced.add(s.signal_id);
  for (const e of run.evidence) if (!firstStepOfRef.has(e.evidence_id)) unreferenced.add(e.evidence_id);
  if (unreferenced.size > 0) {
    warnings.push(
      `${unreferenced.size} signal or evidence item(s) are not referenced by any event and are shown at every step: ` +
        [...unreferenced].slice(0, 8).join(", ") +
        (unreferenced.size > 8 ? ", ..." : "") +
        ".",
    );
  }

  // A document request is tied to the step of its `request_made` event; its outcome to the first
  // `document_read` event after that. An accusation is tied to the `person_accused` event of the
  // person with that employee number.
  const sentStep = (tx: string): number | null => firstRequestMade.get(tx) ?? firstNonProposal.get(tx) ?? null;
  const readStep = (tx: string): number | null => {
    const sent = sentStep(tx);
    if (sent === null) return null;
    for (let i = sent - 1; i < events.length; i++) {
      const event = events[i]!;
      if (event.type === "document_read" && event.refs.includes(tx)) return i + 1;
    }
    return sent;
  };
  const personByEmployee = new Map<string, string>();
  for (const p of run.persons) personByEmployee.set(p.employee_number, p.person_id);

  const ledgerSteps = run.request_ledger.map((entry): number | null => {
    switch (entry.event) {
      case "sent":
      case "received":
      case "voided":
        return sentStep(entry.transaction_id);
      case "outcome":
        return readStep(entry.transaction_id);
      case "accusation_sent":
      case "accusation_answer": {
        const personId = personByEmployee.get(entry.employee_id);
        return personId === undefined ? null : (firstAccused.get(personId) ?? null);
      }
    }
  });
  const unlinkedLines = ledgerSteps.filter((s) => s === null).length;
  if (unlinkedLines > 0) {
    warnings.push(
      `${unlinkedLines} request-ledger line(s) are not tied to any event; they are shown at the last step only.`,
    );
  }

  const nextRequestSteps = run.next_requests.map((r) => firstStepOfRef.get(r.transaction_id) ?? null);

  // An evidence item counts towards a link's proof level from the first `proof_level_changed` event
  // of that link that references it; if no such event exists, from the step it becomes visible.
  const proofSteps = new Map<string, Map<string, number>>();
  events.forEach((event, i) => {
    if (event.type !== "proof_level_changed" || event.person_id === null || event.case_id === null) return;
    const key = linkKey(event.person_id, event.case_id);
    let perLink = proofSteps.get(key);
    if (!perLink) proofSteps.set(key, (perLink = new Map()));
    for (const ref of event.refs) if (!perLink.has(ref)) perLink.set(ref, i + 1);
  });

  // A decision recorded in the run file without an `auditor_decision` event has no step: like an
  // unreferenced item it is shown at every step, and reported.
  const evidenceIds = new Set(run.evidence.map((e) => e.evidence_id));
  const decidedEvidence = new Set<string>();
  const decidedLinks = new Set<string>();
  for (const event of events) {
    if (event.type !== "auditor_decision") continue;
    const evidenceRefs = event.refs.filter((ref) => evidenceIds.has(ref));
    if (evidenceRefs.length > 0) for (const ref of evidenceRefs) decidedEvidence.add(ref);
    else if (event.person_id !== null && event.case_id !== null) decidedLinks.add(linkKey(event.person_id, event.case_id));
  }
  const undatedDecisions =
    run.evidence.filter((e) => e.auditor_decision !== null && !decidedEvidence.has(e.evidence_id)).length +
    run.person_case_links.filter((l) => l.auditor_decision !== null && !decidedLinks.has(linkKey(l.person_id, l.case_id))).length;
  if (undatedDecisions > 0) {
    warnings.push(
      `${undatedDecisions} recorded auditor decision(s) have no auditor_decision event and are shown at every step.`,
    );
  }

  const prepared: Prepared = {
    run,
    events,
    finalLinks,
    firstStepOfRef,
    unreferenced,
    ledgerSteps,
    nextRequestSteps,
    proofSteps,
    decidedEvidence,
    decidedLinks,
    warnings,
  };
  preparedCache.set(run, prepared);
  return prepared;
}

interface MutableLink extends Omit<ReplayLink, "status" | "proof_evidence_ids" | "proof_steps" | "proof_note" | "in_event_log"> {
  explicit_status: "cleared" | "accused" | null;
}

function isVerdict(value: unknown): value is Verdict {
  return value === "accepted" || value === "rejected";
}

export function deriveStatus(
  explicit: "cleared" | "accused" | null,
  posterior: number | null,
  proofLevel: number,
  thresholds: Run["thresholds"],
): LinkStatus {
  if (explicit !== null) return explicit;
  const meetsBoth =
    posterior !== null &&
    posterior >= thresholds.accuse_min_probability &&
    proofLevel >= thresholds.accuse_min_proof_level;
  return meetsBoth ? "ready_to_accuse" : "candidate";
}

/**
 * Applies the first `step` events. `onEvent` is called after each one with the links as they stand,
 * which lets other derivations (the curve) reuse exactly this logic.
 */
function fold(
  prepared: Prepared,
  step: number,
  onEvent?: (event: RunEvent, stepNumber: number, links: Map<string, MutableLink>) => void,
): { links: Map<string, MutableLink>; decisions: Map<string, Decision>; warnings: string[]; visible: Set<string> } {
  const { run, events, finalLinks } = prepared;
  const links = new Map<string, MutableLink>();
  const decisions = new Map<string, Decision>();
  const warnings: string[] = [];
  const visible = new Set<string>(prepared.unreferenced);
  const evidenceById = new Map(run.evidence.map((e) => [e.evidence_id, e] as const));

  for (let i = 0; i < step; i++) {
    const event = events[i]!;
    const stepNumber = i + 1;
    for (const ref of event.refs) visible.add(ref);

    let link: MutableLink | undefined;
    if (event.person_id !== null && event.case_id !== null) {
      const key = linkKey(event.person_id, event.case_id);
      link = links.get(key);
      if (!link) {
        const final = finalLinks.get(key);
        if (!final) {
          warnings.push(
            `Event seq ${event.seq} names ${event.person_id} / ${event.case_id}, which has no entry in person_case_links: prior and user ID are unknown.`,
          );
        }
        const priorOdds = final ? final.suspicion.prior_odds : null;
        const priorProbability = priorOdds === null ? null : priorOdds / (1 + priorOdds);
        link = {
          person_id: event.person_id,
          case_id: event.case_id,
          user_id: final ? final.user_id : null,
          prior_odds: priorOdds,
          prior_probability: priorProbability,
          ratios: [],
          posterior_probability: priorProbability,
          proof_level: 0,
          explicit_status: null,
          cleared_reason: null,
          cleared_refs: [],
          auditor_decision: null,
          first_step: stepNumber,
          last_step: stepNumber,
        };
        links.set(key, link);
      }
      link.last_step = stepNumber;
    }

    switch (event.type) {
      case "probability_changed": {
        if (!link) {
          warnings.push(`Event seq ${event.seq} (probability_changed) names no person and case; ignored.`);
          break;
        }
        const { from, to, likelihood_ratio: name } = event.data as {
          from?: unknown;
          to?: unknown;
          likelihood_ratio?: unknown;
        };
        if (typeof from !== "number" || typeof to !== "number" || typeof name !== "string") {
          warnings.push(`Event seq ${event.seq} (probability_changed) lacks from, to or likelihood_ratio; ignored.`);
          break;
        }
        const before = link.posterior_probability;
        if (before !== null && Math.abs(before - from) > PROBABILITY_TOLERANCE) {
          warnings.push(
            `Event seq ${event.seq}: probability_changed says from ${from}, but the value before was ${before}.`,
          );
        }
        // Ratio values live on the final link only. Match by name, in order, each final ratio once.
        const final = finalLinks.get(linkKey(link.person_id, link.case_id));
        const usedOfName = link.ratios.filter((r) => r.name === name && r.ratio !== null).length;
        const match = final?.suspicion.likelihood_ratios.filter((r) => r.name === name)[usedOfName];
        if (final && !match) {
          warnings.push(
            `Event seq ${event.seq}: likelihood ratio "${name}" is not listed on the link ${link.person_id} / ${link.case_id}; its ratio is unknown.`,
          );
        }
        link.ratios.push({
          name,
          ratio: match ? match.ratio : null,
          signal_id: match ? match.signal_id : null,
          evidence_id: match ? match.evidence_id : null,
          refs: [...event.refs],
          from,
          to,
          seq: event.seq,
          step: stepNumber,
        });
        link.posterior_probability = to;
        break;
      }
      case "proof_level_changed": {
        if (!link) {
          warnings.push(`Event seq ${event.seq} (proof_level_changed) names no person and case; ignored.`);
          break;
        }
        const { from, to } = event.data as { from?: unknown; to?: unknown };
        if (typeof from !== "number" || typeof to !== "number") {
          warnings.push(`Event seq ${event.seq} (proof_level_changed) lacks from or to; ignored.`);
          break;
        }
        if (from !== link.proof_level) {
          warnings.push(
            `Event seq ${event.seq}: proof_level_changed says from ${from}, but the level before was ${link.proof_level}.`,
          );
        }
        link.proof_level = to;
        break;
      }
      case "person_cleared": {
        if (!link) {
          warnings.push(`Event seq ${event.seq} (person_cleared) names no person and case; ignored.`);
          break;
        }
        const reason = (event.data as { reason?: unknown }).reason;
        link.explicit_status = "cleared";
        link.cleared_reason = typeof reason === "string" ? reason : null;
        link.cleared_refs = [...event.refs];
        break;
      }
      case "person_accused": {
        if (!link) {
          warnings.push(`Event seq ${event.seq} (person_accused) names no person and case; ignored.`);
          break;
        }
        link.explicit_status = "accused";
        break;
      }
      case "auditor_decision": {
        const verdict = (event.data as { verdict?: unknown }).verdict;
        if (!isVerdict(verdict)) {
          warnings.push(`Event seq ${event.seq} (auditor_decision) carries no verdict; ignored.`);
          break;
        }
        // The event carries only the verdict. Who, when and the note come from the run file's own
        // decision record if it agrees; otherwise only what the event itself says is kept.
        const fromEvent: Decision = { verdict, by: "auditor", ts: event.ts, note: null };
        const evidenceRefs = event.refs.filter((ref) => evidenceById.has(ref));
        if (evidenceRefs.length > 0) {
          for (const ref of evidenceRefs) {
            const recorded = evidenceById.get(ref)!.auditor_decision;
            decisions.set(ref, recorded && recorded.verdict === verdict ? recorded : fromEvent);
          }
        } else if (link) {
          const recorded = finalLinks.get(linkKey(link.person_id, link.case_id))?.auditor_decision;
          link.auditor_decision = recorded && recorded.verdict === verdict ? recorded : fromEvent;
        } else {
          warnings.push(`Event seq ${event.seq} (auditor_decision) names neither an evidence item nor a link; ignored.`);
        }
        break;
      }
      default:
        break;
    }
    onEvent?.(event, stepNumber, links);
  }
  return { links, decisions, warnings, visible };
}

function clampStep(prepared: Prepared, step: number): number {
  if (!Number.isFinite(step)) return prepared.events.length;
  return Math.max(0, Math.min(prepared.events.length, Math.trunc(step)));
}

/** The state after the first `step` events (0 = nothing applied, `events.length` = final state). */
export function replay(run: Run, step: number): ReplayState {
  const prepared = prepare(run);
  const n = clampStep(prepared, step);
  const total = prepared.events.length;
  const { links: mutable, decisions, warnings, visible } = fold(prepared, n);

  const links: ReplayLink[] = [];
  for (const [key, link] of mutable) {
    const final = prepared.finalLinks.get(key);
    const perLink = prepared.proofSteps.get(key);
    const proofEvidence = (final ? final.proof_evidence_ids : []).filter((id) => {
      const from = perLink?.get(id) ?? prepared.firstStepOfRef.get(id) ?? 0;
      return from <= n;
    });
    const { explicit_status, ...rest } = link;
    links.push({
      ...rest,
      auditor_decision:
        link.auditor_decision ?? (final && !prepared.decidedLinks.has(key) ? final.auditor_decision : null),
      proof_evidence_ids: proofEvidence,
      proof_steps: (final?.proof_steps ?? []).filter((s) => s.level <= link.proof_level),
      proof_note: final && final.proof_note !== undefined && link.proof_level === final.proof_level ? final.proof_note : null,
      status: deriveStatus(explicit_status, link.posterior_probability, link.proof_level, run.thresholds),
      in_event_log: true,
    });
  }
  for (const evidence of run.evidence) {
    if (evidence.auditor_decision !== null && !prepared.decidedEvidence.has(evidence.evidence_id)) {
      decisions.set(evidence.evidence_id, evidence.auditor_decision);
    }
  }

  const ledger: VisibleLedgerEntry[] = [];
  run.request_ledger.forEach((entry, index) => {
    const from = prepared.ledgerSteps[index] ?? null;
    if (from === null ? n === total : from <= n) ledger.push({ entry, index, linked: from !== null });
  });

  const nextRequests: VisibleNextRequest[] = [];
  run.next_requests.forEach((request, index) => {
    const from = prepared.nextRequestSteps[index] ?? null;
    if (from === null ? n === total : from <= n) nextRequests.push({ request, index, linked: from !== null });
  });

  return {
    step: n,
    total,
    current: n > 0 ? prepared.events[n - 1]! : null,
    links,
    visible,
    evidence_decisions: decisions,
    ledger,
    next_requests: nextRequests,
    warnings: [...prepared.warnings, ...warnings],
  };
}

function sameSet(a: readonly string[], b: readonly string[]): boolean {
  if (a.length !== b.length) return false;
  const set = new Set(a);
  return b.every((x) => set.has(x));
}

/**
 * Differences between a replayed state and the run file's final `person_case_links` and recorded
 * decisions. Empty for the full replay of a consistent run.
 */
export function compareWithFinal(run: Run, state: ReplayState): string[] {
  const diffs: string[] = [];
  const replayed = new Map(state.links.map((l) => [linkKey(l.person_id, l.case_id), l] as const));

  for (const final of run.person_case_links) {
    const key = linkKey(final.person_id, final.case_id);
    const label = `${final.person_id} / ${final.case_id}`;
    const link = replayed.get(key);
    if (!link) {
      diffs.push(`${label}: listed in person_case_links, but no event names this person and case.`);
      continue;
    }
    const p = link.posterior_probability;
    if (p === null || Math.abs(p - final.suspicion.posterior_probability) > PROBABILITY_TOLERANCE) {
      diffs.push(`${label}: suspicion is ${p ?? "unknown"} in the replay, ${final.suspicion.posterior_probability} in person_case_links.`);
    }
    if (link.proof_level !== final.proof_level) {
      diffs.push(`${label}: proof level is ${link.proof_level} in the replay, ${final.proof_level} in person_case_links.`);
    }
    if (link.status !== final.status) {
      diffs.push(`${label}: status is ${link.status} in the replay, ${final.status} in person_case_links.`);
    }
    if (link.cleared_reason !== final.cleared_reason) {
      diffs.push(
        `${label}: cleared reason is ${JSON.stringify(link.cleared_reason)} in the replay, ${JSON.stringify(final.cleared_reason)} in person_case_links.`,
      );
    }
    if (!sameSet(link.proof_evidence_ids, final.proof_evidence_ids)) {
      diffs.push(
        `${label}: proof evidence is [${link.proof_evidence_ids.join(", ")}] in the replay, [${final.proof_evidence_ids.join(", ")}] in person_case_links.`,
      );
    }
    const replayedNames = link.ratios.map((r) => r.name).sort();
    const finalNames = final.suspicion.likelihood_ratios.map((r) => r.name).sort();
    if (replayedNames.join("\u0000") !== finalNames.join("\u0000")) {
      diffs.push(
        `${label}: the event log applies the likelihood ratios [${replayedNames.join(", ")}], person_case_links lists [${finalNames.join(", ")}].`,
      );
    }
    const replayVerdict = link.auditor_decision?.verdict ?? null;
    const finalVerdict = final.auditor_decision?.verdict ?? null;
    if (replayVerdict !== finalVerdict) {
      diffs.push(`${label}: auditor decision is ${replayVerdict} in the replay, ${finalVerdict} in person_case_links.`);
    }
  }
  for (const link of state.links) {
    if (!prepare(run).finalLinks.has(linkKey(link.person_id, link.case_id))) {
      diffs.push(`${link.person_id} / ${link.case_id}: named in the event log, but missing from person_case_links.`);
    }
  }
  for (const evidence of run.evidence) {
    const replayVerdict = state.evidence_decisions.get(evidence.evidence_id)?.verdict ?? null;
    const finalVerdict = evidence.auditor_decision?.verdict ?? null;
    if (replayVerdict !== finalVerdict) {
      diffs.push(
        `${evidence.evidence_id}: auditor decision is ${replayVerdict} in the replay, ${finalVerdict} in the evidence record.`,
      );
    }
  }
  return diffs;
}

/**
 * Links that person_case_links lists although no event names them. They cannot be replayed, so the
 * UI shows them at the last step only, taken from the run file as they stand and marked as such
 * (`compareWithFinal` reports each of them as well).
 */
export function linksOutsideLog(run: Run, state: ReplayState): ReplayLink[] {
  if (state.step !== state.total) return [];
  const replayed = new Set(state.links.map((l) => linkKey(l.person_id, l.case_id)));
  return run.person_case_links
    .filter((final) => !replayed.has(linkKey(final.person_id, final.case_id)))
    .map((final) => ({
      person_id: final.person_id,
      case_id: final.case_id,
      user_id: final.user_id,
      prior_odds: final.suspicion.prior_odds,
      prior_probability: final.suspicion.prior_odds / (1 + final.suspicion.prior_odds),
      ratios: final.suspicion.likelihood_ratios.map((r) => ({ ...r, refs: [], from: null, to: null, seq: null, step: null })),
      posterior_probability: final.suspicion.posterior_probability,
      proof_level: final.proof_level,
      proof_evidence_ids: final.proof_evidence_ids,
      proof_steps: final.proof_steps ?? [],
      proof_note: final.proof_note ?? null,
      status: final.status,
      cleared_reason: final.cleared_reason,
      cleared_refs: [],
      auditor_decision: final.auditor_decision,
      first_step: state.total,
      last_step: state.total,
      in_event_log: false,
    }));
}

/**
 * Transaction IDs that count against the cap, exactly as the sample client counts them: an ID
 * counts from its `sent` line until a `voided` line; voided and sent again counts once.
 */
export function countedIds(entries: readonly RequestLedgerEntry[], caseName?: string): string[] {
  // Keyed by case and ID: the same transaction ID in two cases is two counted requests.
  const counted = new Map<string, string>();
  for (const entry of entries) {
    if (caseName !== undefined && entry.case !== caseName) continue;
    if (entry.event !== "sent" && entry.event !== "voided") continue;
    const key = JSON.stringify([entry.case, entry.transaction_id]);
    if (entry.event === "sent") counted.set(key, entry.transaction_id);
    else counted.delete(key);
  }
  return [...counted.values()];
}

export interface CurvePoint {
  /** Transaction IDs requested and counted so far. */
  requests: number;
  /** Persons with at least one case meeting both thresholds (ready to accuse or accused). */
  found: number;
  /** Persons with at least one case in status accused. */
  accused: number;
  /** 1-based step of the `request_made` event that brought the count to `requests` (0 for the origin). */
  step: number;
}

export interface Curve {
  /** One point per number of requests, from 0 to the number of counted requests. */
  points: CurvePoint[];
  /** Step of the k-th counted request, in order. */
  requestSteps: number[];
  /** `request_made` events whose refs matched no `sent` line of the request ledger (counted as one ID). */
  unmatchedRequests: number;
  /** `request_made` events for an ID the ledger voided and never sent again (not counted). */
  voidedRequests: number;
}

/**
 * "Persons found vs requests", from the event log.
 *
 * x is the number of counted document requests: every transaction ID of a `request_made` event that
 * the request ledger counts (a voided ID does not count, an ID voided and sent again counts once).
 *
 * A person is "found" while one of their links meets both thresholds. The person counts from the
 * request whose document the finding relies on: the latest requested document among the evidence
 * behind the link (the evidence of its likelihood ratios and of its proof-level steps). An engine
 * that logs all requests first and reads the documents afterwards therefore still yields a curve
 * per request. A finding that rests on free data alone counts from the number of requests made when
 * it was established. Accusations count from the number of requests made when they were recorded.
 */
export function computeCurve(run: Run): Curve {
  const prepared = prepare(run);
  const sentIds = new Set<string>();
  for (const entry of run.request_ledger) if (entry.event === "sent") sentIds.add(entry.transaction_id);
  const counted = new Set(countedIds(run.request_ledger));
  const transactionOfEvidence = new Map(run.evidence.map((e) => [e.evidence_id, e.source.transaction_id] as const));

  /** Order of each counted transaction ID among the requests (1-based). */
  const order = new Map<string, number>();
  const requestSteps: number[] = [];
  let unmatchedRequests = 0;
  let voidedRequests = 0;

  const foundDelta: number[] = [0];
  const accusedDelta: number[] = [0];
  const bump = (deltas: number[], at: number, by: number) => {
    while (deltas.length <= at) deltas.push(0);
    deltas[at]! += by;
  };
  const proofRefs = new Map<string, Set<string>>();
  const foundLinks = new Map<string, Set<string>>();
  const foundSince = new Map<string, number>();
  const accusedLinks = new Map<string, Set<string>>();

  fold(prepared, prepared.events.length, (event, stepNumber, links) => {
    if (event.type === "request_made") {
      const ids = new Set(event.refs.filter((ref) => sentIds.has(ref)));
      if (ids.size === 0) {
        unmatchedRequests += 1;
        requestSteps.push(stepNumber);
      }
      for (const id of ids) {
        if (!counted.has(id)) voidedRequests += 1;
        else if (!order.has(id)) {
          requestSteps.push(stepNumber);
          order.set(id, requestSteps.length);
        }
      }
    }
    if (event.person_id === null || event.case_id === null) return;
    const key = linkKey(event.person_id, event.case_id);
    const link = links.get(key);
    if (!link) return;
    const requests = requestSteps.length;
    if (event.type === "proof_level_changed") {
      let refs = proofRefs.get(key);
      if (!refs) proofRefs.set(key, (refs = new Set()));
      for (const ref of event.refs) if (transactionOfEvidence.has(ref)) refs.add(ref);
    }

    const status = deriveStatus(link.explicit_status, link.posterior_probability, link.proof_level, run.thresholds);
    const person = link.person_id;

    const isFound = status === "ready_to_accuse" || status === "accused";
    let mine = foundLinks.get(person);
    if (isFound && !mine?.has(key)) {
      // The latest requested document among the evidence behind this link.
      let latest: number | null = null;
      const behind = [...link.ratios.map((r) => r.evidence_id), ...(proofRefs.get(key) ?? [])];
      for (const evidenceId of behind) {
        const transaction = evidenceId === null ? undefined : transactionOfEvidence.get(evidenceId);
        const k = transaction === null || transaction === undefined ? undefined : order.get(transaction);
        if (k !== undefined && (latest === null || k > latest)) latest = k;
      }
      const at = latest ?? requests;
      if (!mine) foundLinks.set(person, (mine = new Set()));
      const since = foundSince.get(person);
      if (mine.size === 0) {
        bump(foundDelta, at, 1);
        foundSince.set(person, at);
      } else if (since !== undefined && at < since) {
        bump(foundDelta, since, -1);
        bump(foundDelta, at, 1);
        foundSince.set(person, at);
      }
      mine.add(key);
    } else if (!isFound && mine?.has(key)) {
      mine.delete(key);
      if (mine.size === 0) {
        bump(foundDelta, requests, -1);
        foundSince.delete(person);
      }
    }

    const isAccused = status === "accused";
    let accusedOf = accusedLinks.get(person);
    if (isAccused && !accusedOf?.has(key)) {
      if (!accusedOf) accusedLinks.set(person, (accusedOf = new Set()));
      if (accusedOf.size === 0) bump(accusedDelta, requests, 1);
      accusedOf.add(key);
    } else if (!isAccused && accusedOf?.has(key)) {
      accusedOf.delete(key);
      if (accusedOf.size === 0) bump(accusedDelta, requests, -1);
    }
  });

  const points: CurvePoint[] = [];
  let found = 0;
  let accused = 0;
  for (let x = 0; x <= requestSteps.length; x++) {
    found += foundDelta[x] ?? 0;
    accused += accusedDelta[x] ?? 0;
    points.push({ requests: x, found, accused, step: x === 0 ? 0 : requestSteps[x - 1]! });
  }
  return { points, requestSteps, unmatchedRequests, voidedRequests };
}
