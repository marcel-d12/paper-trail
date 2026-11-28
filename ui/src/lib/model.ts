// Lookups over one run file: entities by ID, where each source is cited, and reference checks.
// Built once per run; independent of the replay step.

import type { Case, Evidence, Person, Relation, Run, Signal, Source, User } from "../types";
import { sourceKey } from "./format";
import { prepare, type Prepared } from "./replay";

/** One place in the run file that cites a source. */
export interface Citation {
  source: Source;
  /** What kind of statement cites it. */
  role:
    | "materiality"
    | "person_record"
    | "user_mapping"
    | "signal"
    | "exoneration_test"
    | "evidence"
    | "amount_term"
    | "relation";
  /** The statement that the source supports, in the run file's own words. */
  statement: string;
  /** ID of the citing item (signal, evidence, case, person, user), for display. */
  item_id: string;
  /** Where to navigate: the person and case this statement belongs to, as far as known. */
  person_id: string | null;
  case_id: string | null;
  /** Signal or evidence ID if the citing item is tied to a replay step. */
  step_ref: string | null;
}

export interface RunIndex {
  run: Run;
  prepared: Prepared;
  persons: Map<string, Person>;
  users: Map<string, User>;
  cases: Map<string, Case>;
  signals: Map<string, Signal>;
  evidence: Map<string, Evidence>;
  usersByPerson: Map<string, User[]>;
  signalsByCase: Map<string, Signal[]>;
  evidenceByCase: Map<string, Evidence[]>;
  /** Cases that a link, signal or evidence item of the run file refers to. */
  referencedCases: Set<string>;
  /** Citations by `sourceKey`. */
  citations: Map<string, Citation[]>;
  /** Citations by transaction ID. */
  citationsByTransaction: Map<string, Citation[]>;
  /** Every transaction ID the run file mentions anywhere. */
  transactionIds: Set<string>;
  /** References that do not resolve inside the run file. Shown, never hidden. */
  referenceProblems: string[];
}

export function personOfUser(index: RunIndex, userId: string | null): Person | null {
  if (userId === null) return null;
  const personId = index.users.get(userId)?.person_id ?? null;
  return personId === null ? null : (index.persons.get(personId) ?? null);
}

export function relationLabel(relation: Relation): string {
  return `${relation.from_user_id} ${relation.kind.replace(/_/g, " ")} ${relation.to_type} ${relation.to_id}`;
}

const indexCache = new WeakMap<Run, RunIndex>();

export function buildIndex(run: Run): RunIndex {
  const cached = indexCache.get(run);
  if (cached) return cached;

  const persons = new Map(run.persons.map((p) => [p.person_id, p] as const));
  const users = new Map(run.users.map((u) => [u.user_id, u] as const));
  const cases = new Map(run.cases.map((c) => [c.case_id, c] as const));
  const signals = new Map(run.signals.map((s) => [s.signal_id, s] as const));
  const evidence = new Map(run.evidence.map((e) => [e.evidence_id, e] as const));

  const usersByPerson = new Map<string, User[]>();
  for (const user of run.users) {
    if (user.person_id === null) continue;
    const list = usersByPerson.get(user.person_id);
    if (list) list.push(user);
    else usersByPerson.set(user.person_id, [user]);
  }

  const signalsByCase = new Map<string, Signal[]>();
  for (const s of run.signals) {
    const list = signalsByCase.get(s.case_id);
    if (list) list.push(s);
    else signalsByCase.set(s.case_id, [s]);
  }
  const evidenceByCase = new Map<string, Evidence[]>();
  for (const e of run.evidence) {
    const list = evidenceByCase.get(e.case_id);
    if (list) list.push(e);
    else evidenceByCase.set(e.case_id, [e]);
  }
  const referencedCases = new Set<string>([...signalsByCase.keys(), ...evidenceByCase.keys(), ...run.person_case_links.map((l) => l.case_id)]);
  const linkCountByCase = new Map<string, { count: number; person_id: string }>();
  for (const l of run.person_case_links) {
    const entry = linkCountByCase.get(l.case_id);
    if (entry) entry.count += 1;
    else linkCountByCase.set(l.case_id, { count: 1, person_id: l.person_id });
  }

  const citations = new Map<string, Citation[]>();
  const citationsByTransaction = new Map<string, Citation[]>();
  const transactionIds = new Set<string>();
  const cite = (c: Citation) => {
    const key = sourceKey(c.source);
    const list = citations.get(key);
    if (list) list.push(c);
    else citations.set(key, [c]);
    const tx = c.source.transaction_id;
    if (tx !== null) {
      transactionIds.add(tx);
      const byTx = citationsByTransaction.get(tx);
      if (byTx) byTx.push(c);
      else citationsByTransaction.set(tx, [c]);
    }
  };
  const personOf = (userId: string | null | undefined): string | null =>
    userId === null || userId === undefined ? null : (users.get(userId)?.person_id ?? null);
  // A case-level item belongs to a person if exactly one link ties that case to a person.
  const soleLinkedPerson = (caseId: string): string | null => {
    const linked = linkCountByCase.get(caseId);
    return linked && linked.count === 1 ? linked.person_id : null;
  };

  if (run.materiality) {
    cite({
      source: run.materiality.source,
      role: "materiality",
      statement: "Materiality figures from the planning document.",
      item_id: "materiality",
      person_id: null,
      case_id: null,
      step_ref: null,
    });
  }
  for (const p of run.persons) {
    cite({
      source: p.source,
      role: "person_record",
      statement: `${p.name}, employee number ${p.employee_number}.`,
      item_id: p.person_id,
      person_id: p.person_id,
      case_id: null,
      step_ref: null,
    });
  }
  for (const u of run.users) {
    if (!u.mapping_source) continue;
    cite({
      source: u.mapping_source,
      role: "user_mapping",
      statement: `User ID ${u.user_id} is mapped to ${u.person_id === null ? "no person" : (persons.get(u.person_id)?.name ?? u.person_id)}.`,
      item_id: u.user_id,
      person_id: u.person_id,
      case_id: null,
      step_ref: null,
    });
  }
  for (const s of run.signals) {
    const person = s.user_ids.map((id) => personOf(id)).find((id) => id !== null) ?? soleLinkedPerson(s.case_id);
    for (const source of s.sources) {
      cite({ source, role: "signal", statement: s.statement, item_id: s.signal_id, person_id: person, case_id: s.case_id, step_ref: s.signal_id });
    }
    for (const source of s.exoneration_test.sources) {
      cite({
        source,
        role: "exoneration_test",
        statement: `${s.exoneration_test.name.replace(/_/g, " ")}: ${s.exoneration_test.reason}`,
        item_id: s.signal_id,
        person_id: person,
        case_id: s.case_id,
        step_ref: s.signal_id,
      });
    }
  }
  for (const e of run.evidence) {
    cite({
      source: e.source,
      role: "evidence",
      statement: e.statement,
      item_id: e.evidence_id,
      person_id: personOf(e.points_to_user_id) ?? soleLinkedPerson(e.case_id),
      case_id: e.case_id,
      step_ref: e.evidence_id,
    });
  }
  for (const c of run.cases) {
    for (const term of c.amount?.terms ?? []) {
      cite({
        source: term.source,
        role: "amount_term",
        statement: `${term.sign === 1 ? "+" : "-"} ${term.label}`,
        item_id: c.case_id,
        person_id: soleLinkedPerson(c.case_id),
        case_id: c.case_id,
        step_ref: null,
      });
    }
  }
  for (const r of run.relations) {
    if (!r.source) continue;
    cite({
      source: r.source,
      role: "relation",
      statement: `${relationLabel(r)} (${r.count} time${r.count === 1 ? "" : "s"}).`,
      item_id: r.from_user_id,
      person_id: personOf(r.from_user_id),
      case_id: null,
      step_ref: null,
    });
  }
  for (const entry of run.request_ledger) {
    if ("transaction_id" in entry) transactionIds.add(entry.transaction_id);
    if (entry.event === "accusation_sent") for (const tx of entry.transaction_ids) transactionIds.add(tx);
  }
  for (const r of run.next_requests) transactionIds.add(r.transaction_id);

  const problems: string[] = [];
  const miss = (what: string, id: string, where: string) => problems.push(`${where}: ${what} "${id}" is not in the run file.`);
  for (const u of run.users) if (u.person_id !== null && !persons.has(u.person_id)) miss("person", u.person_id, `user ${u.user_id}`);
  // Events name a link by person and case only. Two links of one person in one case (two user
  // IDs of the same person) cannot be told apart in the replay.
  const seenLinks = new Map<string, string>();
  for (const l of run.person_case_links) {
    const key = JSON.stringify([l.person_id, l.case_id]);
    const other = seenLinks.get(key);
    if (other !== undefined) {
      problems.push(
        `person_case_links lists ${l.person_id} / ${l.case_id} more than once (user IDs ${other} and ${l.user_id}); the event log names a link by person and case only, so the replay cannot tell them apart.`,
      );
    } else seenLinks.set(key, l.user_id);
  }
  for (const l of run.person_case_links) {
    const where = `link ${l.person_id} / ${l.case_id}`;
    if (!persons.has(l.person_id)) miss("person", l.person_id, where);
    if (!cases.has(l.case_id)) miss("case", l.case_id, where);
    if (!users.has(l.user_id)) miss("user", l.user_id, where);
    else if (users.get(l.user_id)!.person_id !== l.person_id) {
      problems.push(`${where}: user ${l.user_id} is not mapped to this person in the user list.`);
    }
    for (const id of l.proof_evidence_ids) if (!evidence.has(id)) miss("evidence item", id, where);
    for (const step of l.proof_steps ?? []) {
      for (const id of step.evidence_ids) if (!evidence.has(id)) miss("evidence item", id, `${where}, proof step ${step.level}`);
      for (const id of step.signal_ids) if (!signals.has(id)) miss("signal", id, `${where}, proof step ${step.level}`);
    }
    for (const r of l.suspicion.likelihood_ratios) {
      if (r.signal_id !== null && !signals.has(r.signal_id)) miss("signal", r.signal_id, `${where}, ratio ${r.name}`);
      if (r.evidence_id !== null && !evidence.has(r.evidence_id)) miss("evidence item", r.evidence_id, `${where}, ratio ${r.name}`);
    }
  }
  for (const s of run.signals) {
    if (!cases.has(s.case_id)) miss("case", s.case_id, `signal ${s.signal_id}`);
    for (const id of s.user_ids) if (!users.has(id)) miss("user", id, `signal ${s.signal_id}`);
  }
  for (const e of run.evidence) {
    if (!cases.has(e.case_id)) miss("case", e.case_id, `evidence ${e.evidence_id}`);
    if (e.points_to_user_id !== null && !users.has(e.points_to_user_id)) miss("user", e.points_to_user_id, `evidence ${e.evidence_id}`);
  }
  for (const r of run.next_requests) {
    for (const id of r.moves_person_ids) if (!persons.has(id)) miss("person", id, `next request ${r.transaction_id}`);
  }
  const unknownRelationUsers = new Set<string>();
  for (const r of run.relations) {
    if (!users.has(r.from_user_id)) unknownRelationUsers.add(r.from_user_id);
    if (r.to_type === "user" && !users.has(r.to_id)) unknownRelationUsers.add(r.to_id);
  }
  for (const id of unknownRelationUsers) miss("user", id, "relations");
  for (const event of run.events) {
    if (event.person_id !== null && !persons.has(event.person_id)) miss("person", event.person_id, `event seq ${event.seq}`);
    if (event.case_id !== null && !cases.has(event.case_id)) miss("case", event.case_id, `event seq ${event.seq}`);
    for (const ref of event.refs) {
      if (!signals.has(ref) && !evidence.has(ref) && !transactionIds.has(ref)) {
        problems.push(`event seq ${event.seq}: ref "${ref}" resolves to no signal, evidence item or transaction in the run file.`);
      }
    }
  }

  const index: RunIndex = {
    run,
    prepared: prepare(run),
    persons,
    users,
    cases,
    signals,
    evidence,
    usersByPerson,
    signalsByCase,
    evidenceByCase,
    referencedCases,
    citations,
    citationsByTransaction,
    transactionIds,
    referenceProblems: problems,
  };
  indexCache.set(run, index);
  return index;
}

/** What an ID from an event's `refs` points to. */
export type ResolvedRef =
  | { kind: "signal"; signal: Signal }
  | { kind: "evidence"; evidence: Evidence }
  | { kind: "transaction"; transaction_id: string }
  | { kind: "unknown"; id: string };

export function resolveRef(index: RunIndex, id: string): ResolvedRef {
  const signal = index.signals.get(id);
  if (signal) return { kind: "signal", signal };
  const evidence = index.evidence.get(id);
  if (evidence) return { kind: "evidence", evidence };
  if (index.transactionIds.has(id)) return { kind: "transaction", transaction_id: id };
  return { kind: "unknown", id };
}
