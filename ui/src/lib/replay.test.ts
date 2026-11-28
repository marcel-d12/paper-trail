import { describe, expect, it } from "vitest";
import { fixtureText, loadEdgeRun, loadFixture, publicRunText } from "../test/runs";
import type { Run } from "../types";
import { compareWithFinal, computeCurve, countedIds, linkKey, replay } from "./replay";

function linkOf(run: Run, step: number, personId: string, caseId: string) {
  return replay(run, step).links.find((l) => linkKey(l.person_id, l.case_id) === linkKey(personId, caseId));
}

describe("replay on the contract fixture", () => {
  const run = loadFixture();

  it("serves the fixture unchanged as the default run", () => {
    expect(JSON.parse(publicRunText)).toEqual(JSON.parse(fixtureText));
  });

  it("has no links and no visible items before the first event", () => {
    const state = replay(run, 0);
    expect(state.links).toEqual([]);
    expect(state.current).toBeNull();
    expect(state.visible.size).toBe(0);
    expect(state.ledger).toEqual([]);
  });

  it("creates a link at the prior with the first event naming it", () => {
    const link = linkOf(run, 1, "P-ALPHA", "C-1")!;
    expect(link.status).toBe("candidate");
    expect(link.proof_level).toBe(0);
    expect(link.prior_odds).toBe(0.05);
    expect(link.posterior_probability).toBeCloseTo(0.05 / 1.05, 10);
    expect(link.ratios).toEqual([]);
    expect(link.user_id).toBe("U_ALPHA");
    expect(linkOf(run, 1, "P-BETA", "C-2")).toBeUndefined();
  });

  it("sets the probability to the event's `to`, one named ratio per event", () => {
    const link = linkOf(run, 2, "P-ALPHA", "C-1")!;
    expect(link.posterior_probability).toBe(0.5);
    expect(link.ratios.map((r) => [r.name, r.ratio, r.from, r.to])).toEqual([["one_person_chain", 20, 0.0476, 0.5]]);
  });

  it("sets cleared status and reason from person_cleared", () => {
    expect(linkOf(run, 6, "P-BETA", "C-2")!.status).toBe("candidate");
    const cleared = linkOf(run, 7, "P-BETA", "C-2")!;
    expect(cleared.status).toBe("cleared");
    expect(cleared.cleared_reason).toBe("Goods return documented.");
  });

  it("derives ready_to_accuse only when both thresholds are met", () => {
    // After seq 9 the probability is above the threshold, the proof level is still 0.
    expect(linkOf(run, 10, "P-ALPHA", "C-1")!.status).toBe("candidate");
    expect(linkOf(run, 10, "P-ALPHA", "C-1")!.proof_evidence_ids).toEqual([]);
    const ready = linkOf(run, 11, "P-ALPHA", "C-1")!;
    expect(ready.status).toBe("ready_to_accuse");
    expect(ready.proof_level).toBe(3);
    expect(ready.proof_evidence_ids).toEqual(["E-1"]);
  });

  it("shows other items from the first event whose refs contain their ID", () => {
    expect(replay(run, 0).visible.has("S-1")).toBe(false);
    expect(replay(run, 1).visible.has("S-1")).toBe(true);
    expect(replay(run, 8).visible.has("E-1")).toBe(false);
    expect(replay(run, 9).visible.has("E-1")).toBe(true);
  });

  it("ties request-ledger lines to request_made and document_read", () => {
    expect(replay(run, 7).ledger).toEqual([]);
    expect(replay(run, 8).ledger.map((l) => l.entry.event)).toEqual(["sent", "received"]);
    expect(replay(run, 9).ledger.map((l) => l.entry.event)).toEqual(["sent", "received", "outcome"]);
    expect(countedIds(replay(run, 8).ledger.map((l) => l.entry))).toEqual(["TX-1001"]);
  });

  it("records the auditor's decision on evidence when its event is reached", () => {
    expect(replay(run, 11).evidence_decisions.size).toBe(0);
    expect(replay(run, 12).evidence_decisions.get("E-1")).toEqual(run.evidence[0]!.auditor_decision);
  });

  it("equals person_case_links at the last step", () => {
    const state = replay(run, run.events.length);
    expect(compareWithFinal(run, state)).toEqual([]);
    expect(state.warnings).toEqual([]);
    for (const final of run.person_case_links) {
      const link = state.links.find((l) => l.person_id === final.person_id && l.case_id === final.case_id)!;
      expect(link.user_id).toBe(final.user_id);
      expect(link.posterior_probability).toBe(final.suspicion.posterior_probability);
      expect(link.proof_level).toBe(final.proof_level);
      expect(link.proof_evidence_ids).toEqual(final.proof_evidence_ids);
      expect(link.status).toBe(final.status);
      expect(link.cleared_reason).toBe(final.cleared_reason);
      expect(link.ratios.map((r) => ({ name: r.name, ratio: r.ratio, signal_id: r.signal_id, evidence_id: r.evidence_id }))).toEqual(
        final.suspicion.likelihood_ratios,
      );
    }
    expect(state.links).toHaveLength(run.person_case_links.length);
  });

  it("clamps the step and never mutates the run", () => {
    const before = JSON.stringify(run);
    expect(replay(run, -5).step).toBe(0);
    expect(replay(run, 10_000).step).toBe(run.events.length);
    expect(replay(run, Number.NaN).step).toBe(run.events.length);
    expect(JSON.stringify(run)).toBe(before);
  });

  it("builds the curve from request_made and status changes", () => {
    const { points, unmatchedRequests } = computeCurve(run);
    expect(unmatchedRequests).toBe(0);
    expect(points[0]).toEqual({ step: 0, requests: 0, found: 0, accused: 0 });
    expect(points[points.length - 1]).toMatchObject({ requests: 1, found: 1, accused: 0 });
  });
});

describe("replay on the edge run", () => {
  const run = loadEdgeRun();

  it("sorts by seq, replays to the final state and reports the unreferenced signal", () => {
    const state = replay(run, run.events.length);
    expect(compareWithFinal(run, state)).toEqual([]);
    expect(state.links).toHaveLength(run.person_case_links.length);
    expect(state.warnings).toHaveLength(2);
    expect(state.warnings.join(" ")).toContain("S-6");
    expect(state.warnings.join(" ")).toContain("request-ledger line(s) are not tied to any event");
  });

  it("keeps one person's cases apart", () => {
    const state = replay(run, run.events.length);
    const alpha = state.links.filter((l) => l.person_id === "P-ALPHA");
    expect(alpha.map((l) => [l.case_id, l.status, l.proof_level]).sort()).toEqual([
      ["C-1", "accused", 4],
      ["C-5", "candidate", 1],
    ]);
    expect(alpha.find((l) => l.case_id === "C-1")!.auditor_decision?.verdict).toBe("accepted");
    expect(state.links.find((l) => l.person_id === "P-BETA" && l.case_id === "C-2")!.status).toBe("ready_to_accuse");
  });

  it("counts IDs like the sample client: voided IDs do not count, a retry counts once", () => {
    const entries = replay(run, run.events.length).ledger.map((l) => l.entry);
    expect(countedIds(entries).sort()).toEqual(["TX-A1", "TX-A2", "TX-B1"]);
    expect(countedIds(entries, "practice")).toEqual([]);
  });

  it("shows unlinked ledger lines and proposals at the last step only", () => {
    const last = replay(run, run.events.length);
    const earlier = replay(run, run.events.length - 1);
    expect(last.ledger.filter((l) => !l.linked).map((l) => l.entry.event)).toEqual(["sent", "voided"]);
    expect(earlier.ledger.some((l) => !l.linked)).toBe(false);
    expect(earlier.next_requests.map((n) => n.request.transaction_id)).toEqual([]);
    expect(last.next_requests.map((n) => [n.request.transaction_id, n.linked])).toEqual([
      ["TX-B2", true],
      ["TX-C9", false],
      ["TX-FREE", false],
    ]);
  });

  it("ties the accusation lines to person_accused", () => {
    const accusedStep = run.events.length - 1; // person_accused is the second to last event
    expect(replay(run, accusedStep - 1).ledger.some((l) => l.entry.event === "accusation_sent")).toBe(false);
    expect(replay(run, accusedStep).ledger.some((l) => l.entry.event === "accusation_sent")).toBe(true);
  });

  it("counts persons, not links, in the curve", () => {
    const { points } = computeCurve(run);
    // Alpha rests on the document of the first request; Beta on a free document, read after the third.
    expect(points.map((p) => [p.requests, p.found, p.accused])).toEqual([
      [0, 0, 0],
      [1, 1, 0],
      [2, 1, 0],
      [3, 2, 1],
    ]);
  });
});

describe("the curve when the log lists all requests before any document is read", () => {
  it("ties a person to the request whose document the finding relies on", () => {
    const run = loadFixture();
    // A second person proven by a second request; the engine logs both requests, then reads Beta's
    // document (request 2) before Alpha's (request 1).
    run.request_ledger.push({ ts: "t", case: "fixture", event: "sent", transaction_id: "TX-2001", reason: "r", expected: null });
    run.evidence.push({
      ...run.evidence[0]!,
      evidence_id: "E-9",
      case_id: "C-2",
      points_to_user_id: "U_BETA",
      auditor_decision: null,
      source: { ...run.evidence[0]!.source, id: "DOC-TX-2001-1", transaction_id: "TX-2001" },
    });
    run.evidence[0]!.auditor_decision = null;
    const beta = run.person_case_links[1]!;
    beta.suspicion = { prior_odds: 0.05, likelihood_ratios: [{ name: "x", ratio: 400, signal_id: null, evidence_id: "E-9" }], posterior_probability: 0.952381 };
    beta.proof_level = 3;
    beta.proof_evidence_ids = ["E-9"];
    beta.status = "ready_to_accuse";
    beta.cleared_reason = null;
    const alpha = run.events.filter((e) => e.person_id === "P-ALPHA" && e.type !== "request_made" && e.type !== "auditor_decision");
    const betaEvent = (type: "probability_changed" | "proof_level_changed", data: Record<string, unknown>) => ({
      seq: 0,
      ts: "t",
      type,
      person_id: "P-BETA",
      case_id: "C-2",
      refs: ["E-9"],
      summary: "",
      data,
    });
    run.events = [
      ...alpha.filter((e) => e.seq < 7),
      { seq: 0, ts: "t", type: "request_made" as const, person_id: null, case_id: null, refs: ["TX-1001"], summary: "", data: {} },
      { seq: 0, ts: "t", type: "request_made" as const, person_id: null, case_id: null, refs: ["TX-2001"], summary: "", data: {} },
      betaEvent("probability_changed", { likelihood_ratio: "x", from: 0.047619, to: 0.952381 }),
      betaEvent("proof_level_changed", { from: 0, to: 3 }),
      ...alpha.filter((e) => e.seq > 7),
    ].map((e, i) => ({ ...e, seq: i }));
    expect(compareWithFinal(run, replay(run, run.events.length))).toEqual([]);
    const curve = computeCurve(run);
    expect(curve.points.map((p) => [p.requests, p.found])).toEqual([
      [0, 0],
      [1, 1],
      [2, 2],
    ]);
    expect(curve.requestSteps).toEqual([3, 4]);
  });

  it("takes a cleared person out again", () => {
    const run = loadFixture();
    run.events.push({ seq: 12, ts: "t", type: "person_cleared", person_id: "P-ALPHA", case_id: "C-1", refs: [], summary: "", data: { reason: "x" } });
    expect(computeCurve(run).points.map((p) => p.found)).toEqual([0, 0]);
  });
});

describe("replay on inconsistent runs", () => {
  it("reports a link that no event names instead of hiding it", () => {
    const run = loadFixture();
    run.person_case_links.push({ ...run.person_case_links[0]!, person_id: "P-BETA", case_id: "C-1", user_id: "U_BETA" });
    const diffs = compareWithFinal(run, replay(run, run.events.length));
    expect(diffs).toHaveLength(1);
    expect(diffs[0]).toContain("no event names this person and case");
  });

  it("reports a final value that the log does not reproduce", () => {
    const run = loadFixture();
    run.person_case_links[0]!.suspicion.posterior_probability = 0.99;
    run.person_case_links[0]!.proof_level = 4;
    const diffs = compareWithFinal(run, replay(run, run.events.length));
    expect(diffs.some((d) => d.includes("suspicion is 0.9091"))).toBe(true);
    expect(diffs.some((d) => d.includes("proof level is 3"))).toBe(true);
  });

  it("warns when `from` does not equal the value before, and still applies `to`", () => {
    const run = loadFixture();
    const event = run.events.find((e) => e.seq === 9)!;
    event.data = { ...event.data, from: 0.3 };
    const state = replay(run, run.events.length);
    expect(state.warnings.some((w) => w.includes("seq 9"))).toBe(true);
    expect(state.links.find((l) => l.person_id === "P-ALPHA")!.posterior_probability).toBe(0.9091);
  });

  it("survives events that name unknown links, ratios or nothing at all", () => {
    const run = loadFixture();
    run.events.push(
      { seq: 12, ts: "x", type: "probability_changed", person_id: "P-NEW", case_id: "C-9", refs: [], summary: "", data: { likelihood_ratio: "unknown", from: 0.1, to: 0.2 } },
      { seq: 13, ts: "x", type: "probability_changed", person_id: "P-ALPHA", case_id: "C-1", refs: [], summary: "", data: { likelihood_ratio: "not_listed", from: 0.9091, to: 0.95 } },
      { seq: 14, ts: "x", type: "person_cleared", person_id: null, case_id: null, refs: [], summary: "", data: {} },
      { seq: 15, ts: "x", type: "auditor_decision", person_id: null, case_id: null, refs: [], summary: "", data: {} },
    );
    const state = replay(run, run.events.length);
    const fresh = state.links.find((l) => l.person_id === "P-NEW")!;
    expect(fresh.prior_odds).toBeNull();
    expect(fresh.posterior_probability).toBe(0.2);
    expect(fresh.ratios[0]!.ratio).toBeNull();
    expect(state.links.find((l) => l.person_id === "P-ALPHA")!.ratios.at(-1)!.ratio).toBeNull();
    expect(state.warnings.length).toBeGreaterThanOrEqual(4);
    expect(compareWithFinal(run, state).length).toBeGreaterThan(0);
  });
});
