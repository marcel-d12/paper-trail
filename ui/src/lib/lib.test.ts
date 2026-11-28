import { describe, expect, it } from "vitest";
import { bigRun, loadEdgeRun, loadFixture } from "../test/runs";
import { amountCheck, gainCheck, materialityCheck, suspicionCalc } from "./calc";
import { evidenceDecision, evidenceDecisionKey, exportDecisions, linkDecision, linkDecisionKey } from "./decisions";
import { fmtAmount, fmtNum, fmtPct, fmtTs, nowStamp, sourceKey } from "./format";
import { checkRun, parseRunText, runUrlFromQuery } from "./load";
import { buildIndex, resolveRef } from "./model";
import { compareWithFinal, computeCurve, replay } from "./replay";
import { originalUrl, servedByCockpit } from "./original";
import { mdCode, mdEscape, mdQuoteLines, reportFilename } from "./report";
import { buildView, personsWithLinks, requestBudget } from "./view";

describe("formatting", () => {
  it("shows probabilities without rounding small or large ones away", () => {
    expect(fmtPct(0.9091)).toBe("90.9 %");
    expect(fmtPct(0.0099)).toBe("0.99 %");
    expect(fmtPct(0.0476)).toBe("4.76 %");
    expect(fmtPct(0.5)).toBe("50 %");
    expect(fmtPct(0.996)).toBe("99.6 %");
    expect(fmtPct(0)).toBe("0 %");
    expect(fmtPct(null)).toBe("unknown");
  });

  it("formats amounts, numbers and timestamps as they stand", () => {
    expect(fmtAmount(10000, "EUR")).toBe("10,000.00 EUR");
    expect(fmtAmount(-2000.5)).toBe("-2,000.50");
    expect(fmtNum(0.05)).toBe("0.05");
    expect(fmtNum(20)).toBe("20");
    expect(fmtTs("2026-01-01T10:03:00+0100")).toBe("2026-01-01 10:03");
    expect(fmtTs("2026-01-01T10:03:27+0100")).toBe("2026-01-01 10:03:27");
    expect(fmtTs("not a time")).toBe("not a time");
    expect(nowStamp(new Date(2026, 10, 28, 9, 5, 7))).toMatch(/^2026-11-28T09:05:07[+-]\d{4}$/);
  });
});

describe("open calculations", () => {
  const run = loadFixture();
  const alpha = replay(run, run.events.length).links.find((l) => l.person_id === "P-ALPHA")!;

  it("multiplies prior odds by the named ratios and compares with the engine's figure", () => {
    const calc = suspicionCalc(alpha);
    expect(calc.expression).toBe("0.05 × 20 × 10 = 10");
    expect(calc.rows.map((r) => r.odds)).toEqual([1, 10]);
    expect(calc.recomputed_probability).toBeCloseTo(10 / 11, 10);
    expect(calc.engine_probability).toBe(0.9091);
    expect(calc.matches).toBe(true);
  });

  it("flags a posterior that does not follow from the factors, and never replaces it", () => {
    const calc = suspicionCalc({ ...alpha, posterior_probability: 0.97 });
    expect(calc.matches).toBe(false);
    expect(calc.engine_probability).toBe(0.97);
  });

  it("does not recompute when a ratio or the prior is unknown", () => {
    const unknownRatio = suspicionCalc({ ...alpha, ratios: [{ ...alpha.ratios[0]!, ratio: null }] });
    expect(unknownRatio.matches).toBeNull();
    expect(unknownRatio.expression).toContain("not computable");
    expect(suspicionCalc({ ...alpha, prior_odds: null }).matches).toBeNull();
  });

  it("checks the amount against its cited ledger lines and against materiality", () => {
    const c = run.cases[0]!;
    expect(amountCheck(c.amount!)).toMatchObject({ sum_of_terms: 10000, net_matches_terms: true, gross_matches: true });
    expect(amountCheck({ ...c.amount!, net: 20000 })).toMatchObject({ net_matches_terms: false, gross_matches: false });
    const m = materialityCheck(c.amount!, c.materiality_ratio, run.materiality);
    expect(m.recomputed_ratio).toBeCloseTo(0.2, 10);
    expect(m.matches).toBe(true);
    expect(m.exceeds).toEqual({ overall: false, performance: false, trivial: true });
    expect(materialityCheck(c.amount!, null, null)).toMatchObject({ recomputed_ratio: null, matches: null, exceeds: null });
    expect(materialityCheck({ ...c.amount!, currency: "USD" }, 0.2, run.materiality).currency_mismatch).toBe(true);
  });

  it("writes the expected gain out as a formula only where the run file gives its factors", () => {
    const edge = loadEdgeRun();
    // (expected persons + optimism bonus) × damage weight
    expect(gainCheck(edge.next_requests[0]!)).toMatchObject({ formula: "expected_persons", matches: true });
    expect(gainCheck(edge.next_requests[0]!)!.product).toBeCloseTo(0.59997, 5);
    expect(gainCheck(edge.next_requests[1]!)).toMatchObject({ formula: "expected_persons", product: 0.25, matches: true });
    expect(gainCheck({ ...edge.next_requests[0]!, expected_gain: 0.9 })).toMatchObject({ matches: false });
    // A file from before `expected_persons` existed: suspicion × damage weight.
    const older = { ...edge.next_requests[0]!, expected_persons: undefined, optimism_bonus: undefined };
    expect(gainCheck(older)).toMatchObject({ formula: "probability", matches: true });
    expect(gainCheck(edge.next_requests[2]!)).toBeNull();
    expect(gainCheck(loadFixture().next_requests[0]!)).toBeNull();
  });

  it("shows the run file's proof steps up to the level reached at the replay step", () => {
    const edge = loadEdgeRun();
    const alphaAt = (step: number) => replay(edge, step).links.find((l) => l.person_id === "P-ALPHA" && l.case_id === "C-1")!;
    // Step 19 raises the proof level to 3, step 28 to 4.
    expect(alphaAt(18).proof_steps).toEqual([]);
    expect(alphaAt(19).proof_steps.map((s) => s.level)).toEqual([2, 3]);
    expect(alphaAt(edge.events.length).proof_steps.map((s) => s.level)).toEqual([2, 3, 4]);
    const beta = replay(edge, edge.events.length).links.find((l) => l.person_id === "P-BETA" && l.case_id === "C-1")!;
    expect(beta.proof_note).toBe("Named only in a routine role (release of a credit note).");
    expect(replay(loadFixture(), 12).links.every((l) => l.proof_steps.length === 0 && l.proof_note === null)).toBe(true);
  });

  it("subtracts negative terms", () => {
    const edge = loadEdgeRun();
    expect(amountCheck(edge.cases[0]!.amount!)).toMatchObject({ sum_of_terms: 10000, net_matches_terms: true });
  });
});

describe("loading a run file", () => {
  it("only ever loads a plain file name next to the page", () => {
    expect(runUrlFromQuery("")).toBe("./run.json");
    expect(runUrlFromQuery("?run=practice.json")).toBe("./practice.json");
    expect(runUrlFromQuery("?theme=dark&run=main-case_2.json")).toBe("./main-case_2.json");
    for (const bad of ["../secret.json", "a/b.json", "https://example.org/x.json", "//example.org/x.json", "run.txt", ".json", "x.json?y"]) {
      expect(runUrlFromQuery(`?run=${encodeURIComponent(bad)}`)).toBe("./run.json");
    }
  });

  it("refuses a file whose items cannot be replayed instead of failing later", () => {
    const run = loadFixture();
    delete (run.signals[0] as Partial<(typeof run.signals)[number]>).exoneration_test;
    const result = checkRun(run);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.errors[0]).toContain("does not follow data contract v0");
  });

  it("accepts both synthetic runs and explains what is wrong with others", () => {
    expect(checkRun(loadFixture()).ok).toBe(true);
    expect(checkRun(loadEdgeRun()).ok).toBe(true);
    expect(parseRunText("{nope")).toMatchObject({ ok: false });
    expect(checkRun([])).toMatchObject({ ok: false });
    const wrong = checkRun({ ...loadFixture(), contract_version: "1", events: undefined });
    expect(wrong.ok).toBe(false);
    if (!wrong.ok) {
      expect(wrong.errors.join(" ")).toContain("contract_version");
      expect(wrong.errors.join(" ")).toContain('"events"');
    }
  });
});

describe("run index", () => {
  it("finds every place that cites the same source", () => {
    const run = loadFixture();
    const index = buildIndex(run);
    const cited = index.citations.get(sourceKey(run.signals[0]!.sources[0]!))!;
    expect(cited.map((c) => c.role).sort()).toEqual(["amount_term", "relation", "signal"]);
    expect(index.citationsByTransaction.get("TX-1001")!.length).toBe(5);
    expect(index.referenceProblems).toEqual([]);
  });

  it("says so when one person has two links in one case, which the event log cannot tell apart", () => {
    const run = loadFixture();
    run.users.push({ user_id: "U_ALPHA2", person_id: "P-ALPHA", mapping_source: null, keyboard_proof_needed: null });
    run.person_case_links.push({ ...run.person_case_links[0]!, user_id: "U_ALPHA2" });
    expect(buildIndex(run).referenceProblems.join(" ")).toContain("lists P-ALPHA / C-1 more than once (user IDs U_ALPHA and U_ALPHA2)");
  });

  it("resolves refs and reports those that do not resolve", () => {
    const index = buildIndex(loadEdgeRun());
    expect(resolveRef(index, "S-1").kind).toBe("signal");
    expect(resolveRef(index, "E-3").kind).toBe("evidence");
    expect(resolveRef(index, "TX-B2").kind).toBe("transaction");
    expect(resolveRef(index, "nope").kind).toBe("unknown");
    expect(index.referenceProblems).toEqual([
      'next request TX-C9: person "P-UNKNOWN" is not in the run file.',
      'relations: user "U_GHOST" is not in the run file.',
    ]);
  });
});

describe("requests", () => {
  it("counts them in the curve as the ledger counts them", () => {
    const run = loadFixture();
    // The engine logs one request_made event per "sent" line: also for a voided ID and for its retry.
    run.request_ledger.push(
      { ts: "t", case: "fixture", event: "sent", transaction_id: "TX-2", reason: "r", expected: null },
      { ts: "t", case: "fixture", event: "voided", transaction_id: "TX-2", reason: "never left", leaderboard_count: 1, counted_cases: ["fixture"] },
      { ts: "t", case: "fixture", event: "sent", transaction_id: "TX-2", reason: "retry", expected: null },
      { ts: "t", case: "fixture", event: "sent", transaction_id: "TX-3", reason: "r", expected: null },
      { ts: "t", case: "fixture", event: "voided", transaction_id: "TX-3", reason: "never left", leaderboard_count: 2, counted_cases: ["fixture"] },
    );
    for (const tx of ["TX-2", "TX-2", "TX-3"]) {
      run.events.push({ seq: run.events.length, ts: "t", type: "request_made", person_id: null, case_id: null, refs: [tx], summary: "", data: {} });
    }
    const curve = computeCurve(run);
    expect(curve.points.at(-1)).toMatchObject({ requests: 2 });
    expect(curve.voidedRequests).toBe(1);
    expect(curve.unmatchedRequests).toBe(0);
    expect(requestBudget(buildView(run, run.events.length)).counted).toEqual(["TX-1001", "TX-2"]);
    expect(compareWithFinal(run, replay(run, run.events.length))).toEqual([]);
  });
});

describe("auditor decisions", () => {
  it("shows the recorded decision until the auditor decides in this session", () => {
    const run = loadFixture();
    const state = replay(run, run.events.length);
    expect(evidenceDecision({}, state, "E-1")).toMatchObject({ verdict: "accepted", origin: "run_file" });
    expect(evidenceDecision({}, state, "E-2")).toBeNull();
    const session = {
      [evidenceDecisionKey("E-1")]: { verdict: "rejected" as const, by: "M. H.", ts: "2026-01-02T09:00:00+0100", note: "illegible" },
      [evidenceDecisionKey("E-2")]: { verdict: "open" as const, by: "M. H.", ts: "2026-01-02T09:01:00+0100", note: null },
      [linkDecisionKey("P-ALPHA", "C-1")]: { verdict: "accepted" as const, by: "M. H.", ts: "2026-01-02T09:02:00+0100", note: null },
    };
    expect(evidenceDecision(session, state, "E-1")).toMatchObject({ verdict: "rejected", origin: "session", note: "illegible" });
    expect(evidenceDecision(session, state, "E-2")).toBeNull();
    expect(linkDecision(session, state.links[0]!)).toMatchObject({ verdict: "accepted", origin: "session" });
    // Before its event the recorded decision is not there yet.
    expect(evidenceDecision({}, replay(run, 11), "E-1")).toBeNull();

    const exported = exportDecisions(run, session, "2026-01-02T10:00:00+0100");
    expect(exported.decisions).toHaveLength(3);
    expect(exported.decisions[0]).toMatchObject({ target: "evidence", evidence_id: "E-1", verdict: "rejected", origin: "session" });
    expect(exported.decisions[0]!.replaces).toEqual(run.evidence[0]!.auditor_decision);
    expect(exported.decisions[2]).toMatchObject({ target: "person_case_link", person_id: "P-ALPHA", case_id: "C-1", replaces: null });
    expect(exportDecisions(run, {}, "x").decisions).toEqual([
      expect.objectContaining({ evidence_id: "E-1", verdict: "accepted", origin: "run_file", replaces: null }),
    ]);
  });
});

describe("report helpers", () => {
  it("escapes Markdown but leaves identifiers readable", () => {
    expect(mdEscape("U_ALPHA posted one_person_chain")).toBe("U_ALPHA posted one_person_chain");
    expect(mdEscape("_emphasis_ *bold* [link](x) <b> | # `code`")).toBe("\\_emphasis\\_ \\*bold\\* \\[link\\](x) \\<b\\> \\| \\# \\`code\\`");
    expect(mdEscape("two\nlines")).toBe("two lines");
    expect(mdCode("plain")).toBe("`plain`");
    expect(mdCode("a `b` c")).toBe("``a `b` c``");
    expect(mdCode("`edge`")).toBe("`` `edge` ``");
    expect(mdQuoteLines("")).toEqual(["> Quote: (empty quote in run file)"]);
    expect(mdQuoteLines("one line")).toEqual(["> Quote: `one line`"]);
    // A quote with line breaks stays verbatim, line by line, inside a fence longer than its backticks.
    expect(mdQuoteLines("Approved by:\n  U_ALPHA ```x```")).toEqual(["> Quote:", "> ````", "> Approved by:", ">   U_ALPHA ```x```", "> ````"]);
    expect(reportFilename("Main case / 2026", "html")).toBe("paper-trail-report-Main-case-2026.html");
    expect(reportFilename("///", "md")).toBe("paper-trail-report-run.md");
  });
});

describe("a larger run", () => {
  it("replays a few thousand events to the final state", () => {
    const run = bigRun(3000, 1);
    expect(run.events.length).toBe(12 + 3000);
    const started = performance.now();
    const state = replay(run, run.events.length);
    expect(compareWithFinal(run, state)).toEqual([]);
    for (const step of [1, 500, 1500, 2999]) expect(replay(run, step).step).toBe(step);
    // Generous bound: a slider move must stay interactive.
    expect(performance.now() - started).toBeLessThan(2000);
    const view = buildView(run, run.events.length);
    expect(personsWithLinks(view)).toHaveLength(2 + 1000);
    expect(requestBudget(view).counted).toEqual(["TX-1001"]);
  });
});

describe("the link from a citation to the original", () => {
  const document = {
    source_type: "requested_document" as const,
    id: "DOC-TX-1001-1",
    transaction_id: "TX-1001",
    locator: { unit: "page" as const, value: "1 line 16" },
    quote: 'Approved by: U_ALPHA & "nobody" else / 100 %',
  };

  it("exists only where the cockpit serves the page", () => {
    expect(servedByCockpit("/ui/")).toBe(true);
    expect(servedByCockpit("/ui/index.html")).toBe(true);
    expect(servedByCockpit("/")).toBe(false);
    expect(servedByCockpit("/ui")).toBe(false);
    expect(servedByCockpit("/preview/ui/")).toBe(false);
    expect(originalUrl(document, "/")).toBeNull();
    expect(originalUrl(document, "/index.html")).toBeNull();
  });

  it("names type, id, locator, quote and transaction, each percent-encoded", () => {
    expect(originalUrl(document, "/ui/")).toBe(
      "/source?type=requested_document&id=DOC-TX-1001-1&unit=page&value=1%20line%2016" +
        "&q=Approved%20by%3A%20U_ALPHA%20%26%20%22nobody%22%20else%20%2F%20100%20%25&tx=TX-1001",
    );
    // What the server reads back is exactly what the run file holds.
    const query = new URLSearchParams(originalUrl(document, "/ui/")!.split("?")[1]);
    expect(Object.fromEntries(query)).toEqual({ type: "requested_document", id: document.id, unit: "page", value: "1 line 16", q: document.quote, tx: "TX-1001" });
  });

  it("keeps the run file's source types and an empty transaction", () => {
    const ledger = { source_type: "ledger" as const, id: "raw/ledger__ledger.csv.gz", transaction_id: null, locator: { unit: "line" as const, value: "2757" }, quote: "TX-1,1,a;b" };
    expect(originalUrl(ledger, "/ui/")).toBe("/source?type=ledger&id=raw%2Fledger__ledger.csv.gz&unit=line&value=2757&q=TX-1%2C1%2Ca%3Bb&tx=");
    const free = { ...ledger, source_type: "free_file" as const, id: "company/staff-directory.csv", quote: "" };
    expect(originalUrl(free, "/ui/index.html")).toBe("/source?type=free_file&id=company%2Fstaff-directory.csv&unit=line&value=2757&q=&tx=");
  });
});
