// Test data: the contract fixture (read from the repository's contract folder, the single source of
// truth) and a second synthetic run covering the schema cases the fixture does not exercise.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { Run } from "../types";

const here = dirname(fileURLToPath(import.meta.url));

export const fixtureText = readFileSync(resolve(here, "../../../contract/fixture.json"), "utf8");
export const publicRunText = readFileSync(resolve(here, "../../public/run.json"), "utf8");

export function loadFixture(): Run {
  return JSON.parse(fixtureText) as Run;
}

export function loadEdgeRun(): Run {
  return JSON.parse(readFileSync(resolve(here, "edge-run.json"), "utf8")) as Run;
}

/** A larger synthetic run: many persons, a few thousand relations and events, all consistent. */
export function bigRun(persons: number, vendors: number): Run {
  const run = loadFixture();
  const source = run.persons[0]!.source;
  for (let i = 0; i < persons; i++) {
    const id = String(i).padStart(4, "0");
    run.persons.push({ person_id: `P-${id}`, name: `Synthetic Person ${id}`, employee_number: `EMP-9${id}`, role: null, department: null, source });
    run.users.push({ user_id: `U_${id}`, person_id: `P-${id}`, mapping_source: source, keyboard_proof_needed: null });
    for (let v = 0; v < vendors; v++) {
      run.relations.push({ from_user_id: `U_${id}`, to_type: "vendor", to_id: `V-${v}`, kind: v % 3 === 0 ? "pays" : "posts", count: 1 + ((i * 7 + v) % 9), source: null });
    }
    run.relations.push({ from_user_id: `U_${id}`, to_type: "user", to_id: `U_${String((i + 1) % persons).padStart(4, "0")}`, kind: "approves_postings_of", count: 3, source: null });
    if (i % 3 !== 0) continue;
    // Every third person gets a link: prior 0.05, one ratio of 4 (odds 0.2, probability 0.1667).
    run.cases.push({ case_id: `C-${id}`, title: `Synthetic case ${id}`, kind: "control_breach", queue: "fraud_candidate", summary: "Synthetic.", amount: null, materiality_ratio: null, standard_refs: [] });
    run.person_case_links.push({
      person_id: `P-${id}`,
      case_id: `C-${id}`,
      user_id: `U_${id}`,
      suspicion: { prior_odds: 0.05, likelihood_ratios: [{ name: "synthetic_rule", ratio: 4, signal_id: null, evidence_id: null }], posterior_probability: 0.1667 },
      proof_level: 1,
      proof_evidence_ids: [],
      status: "candidate",
      cleared_reason: null,
      auditor_decision: null,
    });
    const base = { ts: "2026-01-01T11:00:00+0100", person_id: `P-${id}`, case_id: `C-${id}`, refs: [] as string[] };
    run.events.push(
      { ...base, seq: run.events.length, type: "signal_found", summary: "Synthetic signal.", data: {} },
      { ...base, seq: run.events.length + 1, type: "probability_changed", summary: "Suspicion up.", data: { likelihood_ratio: "synthetic_rule", from: 0.0476, to: 0.1667 } },
      { ...base, seq: run.events.length + 2, type: "proof_level_changed", summary: "Proof level 0 to 1.", data: { from: 0, to: 1 } },
    );
  }
  return run;
}
