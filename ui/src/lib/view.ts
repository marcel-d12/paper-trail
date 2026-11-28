// What the views and the report read: the run index plus the replayed state at one step.

import type { Case, Evidence, LinkStatus, Person, Run, Signal } from "../types";
import { buildIndex, type RunIndex } from "./model";
import { compareWithFinal, countedIds, linksOutsideLog, replay, type ReplayLink, type ReplayState } from "./replay";

export interface View {
  index: RunIndex;
  run: Run;
  state: ReplayState;
  /** Replayed links, plus (at the last step only) links the run file lists outside the event log. */
  links: ReplayLink[];
  /** The same links by person and by case, strongest first. */
  linksByPerson: Map<string, ReplayLink[]>;
  linksByCase: Map<string, ReplayLink[]>;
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

const STATUS_ORDER: Record<LinkStatus, number> = { accused: 0, ready_to_accuse: 1, candidate: 2, cleared: 3 };

/** Strongest first: status, then proof level, then suspicion. */
export function compareLinks(a: ReplayLink, b: ReplayLink): number {
  return (
    (STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9) ||
    b.proof_level - a.proof_level ||
    (b.posterior_probability ?? -1) - (a.posterior_probability ?? -1) ||
    a.person_id.localeCompare(b.person_id) ||
    a.case_id.localeCompare(b.case_id)
  );
}

function groupBy(links: ReplayLink[], key: (link: ReplayLink) => string): Map<string, ReplayLink[]> {
  const groups = new Map<string, ReplayLink[]>();
  for (const link of links) {
    const list = groups.get(key(link));
    if (list) list.push(link);
    else groups.set(key(link), [link]);
  }
  return groups;
}

export function buildView(run: Run, step: number): View {
  const index = buildIndex(run);
  const state = replay(run, step);
  // Sorted once, so every grouping below is strongest first.
  const links = [...state.links, ...linksOutsideLog(run, state)].sort(compareLinks);
  return {
    index,
    run,
    state,
    links,
    linksByPerson: groupBy(links, (l) => l.person_id),
    linksByCase: groupBy(links, (l) => l.case_id),
    isFinal: state.step === state.total,
    finalDiffs: finalDiffs(run),
  };
}

const NONE: ReplayLink[] = [];

export function linksOfPerson(view: View, personId: string): ReplayLink[] {
  return view.linksByPerson.get(personId) ?? NONE;
}

export function linksOfCase(view: View, caseId: string): ReplayLink[] {
  return view.linksByCase.get(caseId) ?? NONE;
}

export interface PersonRow {
  person_id: string;
  /** Null if a link names a person the run file does not list. */
  person: Person | null;
  links: ReplayLink[];
}

/** Persons with at least one link at this step, strongest first. */
export function personsWithLinks(view: View): PersonRow[] {
  // `view.links` is sorted, and a Map keeps insertion order: the first link of each person is the
  // strongest, and persons come out in the order of their strongest link.
  return [...view.linksByPerson.entries()].map(([person_id, links]) => ({
    person_id,
    person: view.index.persons.get(person_id) ?? null,
    links,
  }));
}

export function personsWithoutLinks(view: View): Person[] {
  return view.run.persons.filter((p) => !view.linksByPerson.has(p.person_id));
}

export function isVisible(view: View, id: string): boolean {
  return view.state.visible.has(id);
}

export function signalsOfCase(view: View, caseId: string): Signal[] {
  return (view.index.signalsByCase.get(caseId) ?? []).filter((s) => isVisible(view, s.signal_id));
}

export function evidenceOfCase(view: View, caseId: string): Evidence[] {
  return (view.index.evidenceByCase.get(caseId) ?? []).filter((e) => isVisible(view, e.evidence_id));
}

/** A case is shown once a link, signal or evidence item of it exists at this step. */
export function caseVisible(view: View, c: Case): boolean {
  if (view.linksByCase.has(c.case_id)) return true;
  if (signalsOfCase(view, c.case_id).length > 0 || evidenceOfCase(view, c.case_id).length > 0) return true;
  // A case nothing refers to has no step; it is shown throughout.
  return !view.index.referencedCases.has(c.case_id);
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
  for (const link of view.links) if (link.status in counts) counts[link.status] += 1;
  return counts;
}
