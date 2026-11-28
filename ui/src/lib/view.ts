// What the views and the report read: the run index plus the replayed state at one step.

import type { Case, Evidence, LinkStatus, Person, Signal } from "../types";
import { buildIndex, type RunIndex } from "./model";
import { compareWithFinal, countedIds, linksOutsideLog, replay, type ReplayLink, type ReplayState } from "./replay";
import type { Run } from "../types";

export interface View {
  index: RunIndex;
  run: Run;
  state: ReplayState;
  /** Replayed links, plus (at the last step only) links the run file lists outside the event log. */
  links: ReplayLink[];
  isFinal: boolean;
  /** Differences between the full replay and person_case_links; empty for a consistent run. */
  finalDiffs: string[];
}

const diffCache = new WeakMap<Run, string[]>();

export function finalDiffs(run: Run): string[] {
  let diffs = diffCache.get(run);
  if (!diffs) {
    diffs = compareWithFinal(run, replay(run, run.events.length));
    diffCache.set(run, diffs);
  }
  return diffs;
}

export function buildView(run: Run, step: number): View {
  const index = buildIndex(run);
  const state = replay(run, step);
  return {
    index,
    run,
    state,
    links: [...state.links, ...linksOutsideLog(run, state)],
    isFinal: state.step === state.total,
    finalDiffs: finalDiffs(run),
  };
}

const STATUS_ORDER: Record<LinkStatus, number> = { accused: 0, ready_to_accuse: 1, candidate: 2, cleared: 3 };

/** Strongest first: status, then proof level, then suspicion. */
export function compareLinks(a: ReplayLink, b: ReplayLink): number {
  return (
    STATUS_ORDER[a.status] - STATUS_ORDER[b.status] ||
    b.proof_level - a.proof_level ||
    (b.posterior_probability ?? -1) - (a.posterior_probability ?? -1) ||
    a.person_id.localeCompare(b.person_id) ||
    a.case_id.localeCompare(b.case_id)
  );
}

export function linksOfPerson(view: View, personId: string): ReplayLink[] {
  return view.links.filter((l) => l.person_id === personId).sort(compareLinks);
}

export function linksOfCase(view: View, caseId: string): ReplayLink[] {
  return view.links.filter((l) => l.case_id === caseId).sort(compareLinks);
}

export interface PersonRow {
  person_id: string;
  /** Null if a link names a person the run file does not list. */
  person: Person | null;
  links: ReplayLink[];
}

/** Persons with at least one link at this step, strongest first. */
export function personsWithLinks(view: View): PersonRow[] {
  const byPerson = new Map<string, ReplayLink[]>();
  for (const link of view.links) {
    const list = byPerson.get(link.person_id);
    if (list) list.push(link);
    else byPerson.set(link.person_id, [link]);
  }
  return [...byPerson.entries()]
    .map(([person_id, links]) => ({ person_id, person: view.index.persons.get(person_id) ?? null, links: links.sort(compareLinks) }))
    .sort((a, b) => compareLinks(a.links[0]!, b.links[0]!));
}

export function personsWithoutLinks(view: View): Person[] {
  const linked = new Set(view.links.map((l) => l.person_id));
  return view.run.persons.filter((p) => !linked.has(p.person_id));
}

export function isVisible(view: View, id: string): boolean {
  return view.state.visible.has(id);
}

export function signalsOfCase(view: View, caseId: string): Signal[] {
  return view.run.signals.filter((s) => s.case_id === caseId && isVisible(view, s.signal_id));
}

export function evidenceOfCase(view: View, caseId: string): Evidence[] {
  return view.run.evidence.filter((e) => e.case_id === caseId && isVisible(view, e.evidence_id));
}

/** A case is shown once a link, signal or evidence item of it exists at this step. */
export function caseVisible(view: View, c: Case): boolean {
  if (view.links.some((l) => l.case_id === c.case_id)) return true;
  if (signalsOfCase(view, c.case_id).length > 0 || evidenceOfCase(view, c.case_id).length > 0) return true;
  // A case nothing refers to has no step; it is shown throughout.
  const referenced =
    view.run.person_case_links.some((l) => l.case_id === c.case_id) ||
    view.run.signals.some((s) => s.case_id === c.case_id) ||
    view.run.evidence.some((e) => e.case_id === c.case_id);
  return !referenced;
}

/** 1-based step at which a signal or evidence item first appears (0 = shown throughout). */
export function firstStep(view: View, id: string): number {
  return view.index.prepared.firstStepOfRef.get(id) ?? 0;
}

export interface RequestBudget {
  cap: number;
  counted: string[];
  sent: number;
  voided: number;
  accusations: number;
  remaining: number;
  /** Counted IDs per `case` value of the ledger, when the ledger covers more than one. */
  perCase: { name: string; counted: number }[];
}

export function requestBudget(view: View): RequestBudget {
  const entries = view.state.ledger.map((l) => l.entry);
  const counted = countedIds(entries);
  const caseNames = [...new Set(entries.map((e) => e.case))];
  return {
    cap: view.run.request_cap,
    counted,
    sent: entries.filter((e) => e.event === "sent").length,
    voided: entries.filter((e) => e.event === "voided").length,
    accusations: entries.filter((e) => e.event === "accusation_sent").length,
    remaining: view.run.request_cap - counted.length,
    perCase: caseNames.length > 1 ? caseNames.map((name) => ({ name, counted: countedIds(entries, name).length })) : [],
  };
}

export function statusCounts(view: View): Record<LinkStatus, number> {
  const counts: Record<LinkStatus, number> = { candidate: 0, cleared: 0, ready_to_accuse: 0, accused: 0 };
  for (const link of view.links) counts[link.status] += 1;
  return counts;
}
