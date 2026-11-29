// Renders the whole app in jsdom on both synthetic runs and walks through every view, the replay,
// the source panel and the auditor's decisions. Any console.error (React warnings included) fails.

import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { bigRun, loadEdgeRun, loadFixture } from "./test/runs";
import type { Run } from "./types";

const TAB_NAMES = ["Overview", "Case files", "Next request", "Request ledger", "Event log", "Cleared and errors", "Report"];

let errors: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  window.localStorage.clear();
  // Path and query too: opening a case file writes `?person=` and `?case=` to the address bar.
  window.history.replaceState(null, "", "/#overview");
  errors = vi.spyOn(console, "error");
});

afterEach(() => {
  cleanup();
  expect(errors.mock.calls).toEqual([]);
});

function tab(name: string): HTMLElement {
  return screen.getByRole("tab", { name: new RegExp(`^${name}`) });
}

function slider(): HTMLInputElement {
  return screen.getByRole("slider", { name: "Replay step" }) as HTMLInputElement;
}

/** The disclosure that holds every signal and evidence item of the open case; it starts closed. */
function record(): HTMLElement {
  return screen.getByRole("button", { name: /Everything recorded for this case/ });
}

/** The cases rendered in full on the page: there must only ever be one. */
function openCases(): string[] {
  return [...document.querySelectorAll("section.card[id^='case-']")].map((section) => section.id);
}

function walkAllViews(run: Run) {
  for (const name of TAB_NAMES) {
    fireEvent.click(tab(name));
    expect(tab(name).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tabpanel").textContent!.length).toBeGreaterThan(40);
    expect(screen.queryByText(/could not be rendered/)).toBeNull();
  }
  // Every step of the replay renders in every view.
  for (const name of TAB_NAMES) {
    fireEvent.click(tab(name));
    for (let step = 0; step <= run.events.length; step++) {
      fireEvent.change(slider(), { target: { value: String(step) } });
      expect(screen.queryByText(/could not be rendered/)).toBeNull();
    }
  }
}

describe("App on the contract fixture", () => {
  it("renders every view at every step without errors", () => {
    const run = loadFixture();
    render(<App initialRun={run} />);
    expect(screen.getByText("AI supports. Auditors decide.")).toBeTruthy();
    expect(screen.getByText("synthetic data")).toBeTruthy();
    expect(screen.queryByText(/does not reproduce person_case_links/)).toBeNull();
    walkAllViews(run);
  });

  it("shows the final state first and the earlier state when the replay moves back", () => {
    render(<App initialRun={loadFixture()} />);
    expect(screen.getByText("Step 12 of 12")).toBeTruthy();
    const table = () => within(screen.getByRole("heading", { name: "Persons and cases" }).closest("section")!);
    expect(table().getByText("Ready to accuse")).toBeTruthy();
    expect(table().getByText("90.9 %")).toBeTruthy();

    fireEvent.change(slider(), { target: { value: "2" } });
    expect(screen.getByText("Step 2 of 12")).toBeTruthy();
    expect(table().getByText("50 %")).toBeTruthy();
    expect(table().queryByText("Ready to accuse")).toBeNull();
    expect(table().queryByText("Example Person Beta")).toBeNull();

    fireEvent.change(slider(), { target: { value: "0" } });
    expect(screen.getAllByText(/No person is linked to a case at this step/).length).toBeGreaterThan(0);
  });

  it("walks from the conclusion to the record: case file, open calculation, source panel", () => {
    render(<App initialRun={loadFixture()} />);
    fireEvent.click(tab("Case files"));
    const panel = screen.getByRole("tabpanel");
    expect(within(panel).getByRole("heading", { name: "Example Person Alpha" })).toBeTruthy();
    expect(within(panel).getByText("EMP-0001")).toBeTruthy();
    // The open calculation starts closed under its own line: the proof chain is what the reader sees first.
    expect(within(panel).queryByLabelText("Product of the odds")).toBeNull();
    fireEvent.click(within(panel).getByRole("button", { name: /open calculation/ }));
    // Prior odds times the named ratios, as in the run file.
    expect(within(panel).getByLabelText("Product of the odds").textContent).toBe("0.05 × 20 × 10 = 10");
    expect(within(panel).getByText(/agrees with the engine's figure/)).toBeTruthy();
    // Amount formula: net, VAT and gross apart.
    expect(within(panel).getByText("10,000.00 EUR")).toBeTruthy();
    expect(within(panel).getByText("1,900.00 EUR")).toBeTruthy();
    expect(within(panel).getByText("11,900.00 EUR")).toBeTruthy();
    expect(within(panel).getByText("The sum of the cited lines equals the net amount.")).toBeTruthy();

    // Everything recorded for the case sits behind a disclosure with its counts; it is opened on demand.
    expect(record().textContent).toContain("1 signal, 1 evidence item");
    expect(record().getAttribute("aria-expanded")).toBe("false");
    expect(within(panel).queryByText("Evidence")).toBeNull();
    fireEvent.click(record());
    expect(record().getAttribute("aria-expanded")).toBe("true");

    // The evidence item cites its source; clicking opens the source panel with the verbatim quote.
    const cite = within(panel)
      .getAllByRole("button", { name: /DOC-TX-1001-1/ })
      .find((b) => b.textContent!.includes("Approved by: U_ALPHA"))!;
    fireEvent.click(cite);
    const source = screen.getByRole("complementary", { name: "Source panel" });
    expect(within(source).getByText("Verbatim quote")).toBeTruthy();
    expect(within(source).getAllByText("Approved by: U_ALPHA").length).toBeGreaterThan(0);
    expect(within(source).getByText(/Statements citing this place \(2\)/)).toBeTruthy();
    expect(within(source).getByText(/Request history of/)).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("complementary", { name: "Source panel" })).toBeNull();
  });

  it("lets the auditor decide, keeps engine figures unchanged and flags contested proof", () => {
    render(<App initialRun={loadFixture()} />);
    fireEvent.change(screen.getByLabelText(/^Auditor/), { target: { value: "M. H." } });
    fireEvent.click(tab("Case files"));
    const panel = screen.getByRole("tabpanel");
    fireEvent.click(record());
    // Pre-filled from the run file.
    expect(within(panel).getByText(/recorded in the run file/)).toBeTruthy();

    const reject = within(panel).getAllByRole("button", { name: /Reject evidence/ })[0]!;
    fireEvent.click(reject);
    expect(reject.getAttribute("aria-pressed")).toBe("true");
    expect(within(panel).getByText(/by M\. H\./)).toBeTruthy();
    expect(within(panel).getByText(/relies on E-1, which the auditor rejected/)).toBeTruthy();
    expect(within(panel).getByText("proof contested")).toBeTruthy();
    // Engine figures stay as they are.
    expect(within(panel).getAllByText("90.9 %").length).toBeGreaterThan(0);

    // The decision survives a remount (local storage) and can be restored.
    cleanup();
    render(<App initialRun={loadFixture()} />);
    fireEvent.click(tab("Case files"));
    expect(screen.getByText("proof contested")).toBeTruthy();
    fireEvent.click(record());
    fireEvent.click(screen.getByRole("button", { name: "Restore recorded decision" }));
    expect(screen.queryByText("proof contested")).toBeNull();
  });

  it("offers a report that cites sources and escapes document text", () => {
    render(<App initialRun={loadFixture()} />);
    fireEvent.click(tab("Report"));
    const preview = screen.getByLabelText("Report preview (Markdown)").textContent!;
    expect(preview).toContain("# Paper Trail: investigation report");
    expect(preview).toContain("Example Person Alpha (EMP-0001)");
    expect(preview).toContain("0.05 × 20 × 10 = 10");
    expect(preview).toContain("Quote: `Approved by: U_ALPHA`");
    expect(preview).toContain("Free file docs/audit_planning.txt, line 12");
  });
});

describe("App on the edge run", () => {
  it("renders every view at every step without errors", () => {
    const run = loadEdgeRun();
    render(<App initialRun={run} />);
    walkAllViews(run);
  });

  it("shows what the fixture does not exercise", () => {
    render(<App initialRun={loadEdgeRun()} />);
    // No materiality, data checks listed, replay consistent.
    expect(screen.getByText(/The run file carries no materiality/)).toBeTruthy();
    expect(screen.getByText(/Data checks: \d+ notes? on the run file/)).toBeTruthy();
    expect(screen.queryByText(/does not reproduce person_case_links/)).toBeNull();

    fireEvent.click(tab("Request ledger"));
    const ledger = screen.getByRole("tabpanel");
    expect(within(ledger).getByText("of cap 10")).toBeTruthy();
    expect(within(ledger).getByText("5 sent − 2 voided; an ID voided and sent again counts once")).toBeTruthy();
    expect(within(ledger).getByText("10 − 3 = 7")).toBeTruthy();
    expect(within(ledger).getByText("Accusation sent")).toBeTruthy();

    fireEvent.click(tab("Next request"));
    const next = screen.getByRole("tabpanel");
    expect(within(next).getByText("not defined (cost 0)")).toBeTruthy();
    // Optional fields of the contract: the expected gain as the product the run file says it is.
    expect(within(next).getByText("0.6 = (expected persons 0.8571 + optimism bonus 0) × damage weight 0.7")).toBeTruthy();
    expect(within(next).getByText("= (0.125 + 0.125) × 1")).toBeTruthy();
    expect(within(next).getAllByText("follow-up").length).toBe(2);
    expect(within(next).getAllByText("below the stop line").length).toBe(1);
    expect(within(next).getByText(/1 proposal below it: the engine would not spend a request on it\. Expected persons below the line add up to 0\.13\./)).toBeTruthy();
    expect(within(next).getByText(/answers on this kind so far: 1 confirmed, 0 cleared/)).toBeTruthy();
    expect(within(next).getByText("7,500.00")).toBeTruthy();
    expect(within(next).queryByText(/do not reproduce this score/)).toBeNull();

    fireEvent.click(tab("Cleared and errors"));
    const cleared = screen.getByRole("tabpanel");
    expect(within(cleared).getByText("Scrapping documented and signed by two persons.")).toBeTruthy();
    expect(within(cleared).getByText(/Posting to the wrong period/)).toBeTruthy();

    fireEvent.click(tab("Case files"));
    const cases = screen.getByRole("tabpanel");
    expect(within(cases).getByRole("heading", { name: "Example Person Alpha" })).toBeTruthy();
    expect(within(cases).getAllByText("Accused").length).toBeGreaterThan(0);
    fireEvent.click(record());
    expect(within(cases).getAllByText("no citation in run file").length).toBeGreaterThan(0);
    expect(within(cases).getByText(/does not count for this person/)).toBeTruthy();
    // Optional proof steps: why the level is what it is, level by level.
    expect(within(cases).getAllByText("Reached because:").length).toBe(3);
    expect(within(cases).getByText(/The ledger line and the approval form agree\./)).toBeTruthy();
    fireEvent.click(within(cases).getByRole("button", { name: /Example Person Beta/ }));
    // The remark belongs to this person's second case: it is shown once that case is the open one.
    expect(screen.queryByText("Named only in a routine role (release of a credit note).")).toBeNull();
    fireEvent.click(within(screen.getByRole("heading", { name: "All cases of this person (2)" }).closest("section")!).getByRole("button", { name: "C-1" }));
    expect(screen.getByText("Named only in a routine role (release of a credit note).")).toBeTruthy();
  });

  it("opens event refs, transactions and network relations in the source panel", () => {
    render(<App initialRun={loadEdgeRun()} />);
    fireEvent.click(tab("Event log"));
    fireEvent.click(within(screen.getByRole("tabpanel")).getAllByRole("button", { name: "TX-A2" })[0]!);
    const source = () => screen.getByRole("complementary", { name: "Source panel" });
    expect(within(source()).getByText(/Request history of/)).toBeTruthy();
    expect(within(source()).getAllByText("Voided").length).toBe(1);

    fireEvent.click(tab("Overview"));
    fireEvent.click(screen.getByRole("button", { name: /U_ALPHA to user U_ALPHA: approves postings of 4 \(self\)/ }));
    expect(within(source()).getByText("self")).toBeTruthy();
    fireEvent.click(within(source()).getByRole("button", { name: /Back/ }));
    expect(within(source()).getByText(/Request history of/)).toBeTruthy();
  });

  it("escapes untrusted document text in the HTML report", async () => {
    const { buildReport, toHtml, toMarkdown } = await import("./lib/report");
    const { buildView } = await import("./lib/view");
    const run = loadEdgeRun();
    const blocks = buildReport(buildView(run, run.events.length), {}, "2026-02-02T10:00:00+0100");
    const html = toHtml(blocks, "t");
    expect(html).not.toContain("<b>Approved</b>");
    expect(html).toContain("&lt;b&gt;Approved&lt;/b&gt; | by: U_ALPHA &amp; &quot;nobody&quot; else `sic`");
    expect(html).not.toContain("<scan>");
    const md = toMarkdown(blocks);
    // Verbatim inside a code span whose fence is longer than the backticks in the quote.
    expect(md).toContain('Quote: `` <b>Approved</b> | by: U_ALPHA & "nobody" else `sic` ``');
    expect(md).toContain("Stamp illegible \\| see \\<scan\\> \\`p.2\\`");
  });
});

describe("one open case per person", () => {
  const persons = () => within(screen.getByRole("navigation", { name: "Persons" }));
  const list = () => within(screen.getByRole("heading", { name: /^All cases of this person/ }).closest("section")!);

  it("renders the strongest case in full and the person's other cases as a list", () => {
    render(<App initialRun={loadEdgeRun()} />);
    fireEvent.click(tab("Case files"));
    // Example Person Alpha has two cases: the accused one is open, the other is a row of the list.
    expect(openCases()).toEqual(["case-C-1"]);
    expect(screen.getByRole("group", { name: "Which case of this person is open" }).textContent).toContain("Case 1 of 2 of this person");
    expect(screen.getByRole("heading", { name: "All cases of this person (2)" })).toBeTruthy();
    expect(list().getByRole("button", { name: "C-1" }).getAttribute("aria-current")).toBe("true");
    expect(list().getByRole("button", { name: "C-5" }).getAttribute("aria-current")).toBeNull();
    const row = list().getByRole("button", { name: "C-5" }).closest("tr")!;
    expect(row.textContent).toContain("Candidate");
    expect(row.textContent).toContain("13 %");
    expect(row.textContent).toContain("1/4");
    // The full record of the open case is not built until it is asked for.
    expect(record().getAttribute("aria-expanded")).toBe("false");
    expect(record().textContent).toContain("2 signals, 3 evidence items");
    expect(document.querySelector("ol.chain")).toBeNull();
    fireEvent.click(record());
    expect(document.querySelectorAll("ol.chain > li").length).toBe(5);
    fireEvent.click(record());
    expect(document.querySelector("ol.chain")).toBeNull();
  });

  it("opens the case selected in the list and keeps the address bar in step", () => {
    render(<App initialRun={loadEdgeRun()} />);
    fireEvent.click(tab("Case files"));
    fireEvent.click(list().getByRole("button", { name: "C-5" }));
    expect(openCases()).toEqual(["case-C-5"]);
    expect(new URLSearchParams(window.location.search).get("person")).toBe("P-ALPHA");
    expect(new URLSearchParams(window.location.search).get("case")).toBe("C-5");
    expect(window.location.hash).toBe("#cases");
    expect(list().getByRole("button", { name: "C-5" }).getAttribute("aria-current")).toBe("true");
    // The switch above the case walks through the list without scrolling to it.
    expect((screen.getByRole("button", { name: /Next case/ }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: /Previous case/ }));
    expect(openCases()).toEqual(["case-C-1"]);
    expect(new URLSearchParams(window.location.search).get("case")).toBe("C-1");
    fireEvent.click(list().getByRole("button", { name: "C-5" }).closest("tr")!);
    expect(openCases()).toEqual(["case-C-5"]);

    // Another person: their strongest case, and no case in the address any more.
    fireEvent.click(persons().getByRole("button", { name: /Example Person Beta/ }));
    expect(openCases()).toEqual(["case-C-2"]);
    expect(window.location.search).toBe("?person=P-BETA");
    // A person with a single case has neither switch nor list.
    fireEvent.click(persons().getByRole("button", { name: /Example Person Gamma/ }));
    expect(openCases()).toEqual(["case-C-3"]);
    expect(screen.queryByRole("group", { name: "Which case of this person is open" })).toBeNull();
    expect(screen.queryByRole("heading", { name: /^All cases of this person/ })).toBeNull();
  });

  it("opens the case named in the address, and falls back to the strongest where the replay has not reached it", () => {
    window.history.replaceState(null, "", "/?person=P-ALPHA&case=C-5#cases");
    const run = loadEdgeRun();
    render(<App initialRun={run} />);
    expect(openCases()).toEqual(["case-C-5"]);
    expect(screen.getByRole("group", { name: "Which case of this person is open" }).textContent).toContain("Case 2 of 2");
    // Every step of the replay shows at most one case in full, whatever the address asks for.
    for (let step = run.events.length; step >= 0; step--) {
      fireEvent.change(slider(), { target: { value: String(step) } });
      expect(openCases().length).toBeLessThanOrEqual(1);
      expect(screen.queryByText(/could not be rendered/)).toBeNull();
    }
    fireEvent.change(slider(), { target: { value: String(run.events.length) } });
    expect(openCases()).toEqual(["case-C-5"]);
  });

  it("lists a person's many cases in portions and always keeps the open one in the list", () => {
    const run = loadFixture();
    const template = run.person_case_links.find((link) => link.person_id === "P-ALPHA")!;
    for (let i = 0; i < 60; i++) {
      const id = `C-X${String(i).padStart(2, "0")}`;
      run.cases.push({ case_id: id, title: `Synthetic case ${i}`, kind: "control_breach", queue: "fraud_candidate", summary: "Synthetic.", amount: null, materiality_ratio: null, standard_refs: [] });
      run.person_case_links.push({
        ...template,
        case_id: id,
        suspicion: { prior_odds: 0.05, likelihood_ratios: [{ name: "synthetic_rule", ratio: 2, signal_id: null, evidence_id: null }], posterior_probability: 0.0909 },
        proof_level: 0,
        proof_evidence_ids: [],
        status: "candidate",
        auditor_decision: null,
      });
      const base = { ts: "2026-01-01T11:00:00+0100", person_id: "P-ALPHA", case_id: id, refs: [] as string[] };
      run.events.push(
        { ...base, seq: run.events.length, type: "signal_found", summary: "Synthetic signal.", data: {} },
        { ...base, seq: run.events.length + 1, type: "probability_changed", summary: "Suspicion up.", data: { likelihood_ratio: "synthetic_rule", from: 0.0476, to: 0.0909 } },
      );
    }
    window.history.replaceState(null, "", "/?person=P-ALPHA&case=C-X59#cases");
    render(<App initialRun={run} />);
    expect(screen.queryByText(/does not reproduce person_case_links/)).toBeNull();
    expect(openCases()).toEqual(["case-C-X59"]);
    expect(screen.getByRole("heading", { name: "All cases of this person (61)" })).toBeTruthy();
    // 25 are listed, plus the open one although it is the last of the 61.
    expect(list().getAllByRole("row").length).toBe(1 + 25 + 1);
    expect(list().getByRole("button", { name: "C-X59" }).getAttribute("aria-current")).toBe("true");
    expect(list().getByText(/25 of 61 cases are listed/)).toBeTruthy();
    fireEvent.click(list().getByRole("button", { name: /Show 36 more/ }));
    expect(list().getAllByRole("row").length).toBe(1 + 61);
  });
});

describe("from a citation to the original", () => {
  const LINK = /Open the original, passage marked/;

  it("links every quoted source of the proof chain and the source panel to the cockpit's document view", () => {
    window.history.replaceState(null, "", "/ui/#cases");
    render(<App initialRun={loadEdgeRun()} />);
    const panel = screen.getByRole("tabpanel");
    const links = within(panel).getAllByRole("link", { name: LINK }) as HTMLAnchorElement[];
    expect(links.length).toBeGreaterThan(0);
    for (const link of links) {
      expect(link.getAttribute("href")).toMatch(/^\/source\?type=(requested_document|free_file|ledger)&id=[^&]+&unit=[^&]+&value=[^&]+&q=[^&]*&tx=[^&]*$/);
      expect(link.target).toBe("_blank");
      expect(link.rel).toBe("noopener");
    }
    // One link per quoted source of the proof chain: the link stands under its citation.
    expect(panel.querySelectorAll(".proofchain .cite-with-original").length).toBe(links.length);
    const first = panel.querySelector(".proofchain .cite-with-original")!;
    const cite = first.querySelector("button.cite")!;
    const source = loadEdgeRun().evidence.map((e) => e.source).find((s) => cite.textContent!.includes(s.id) && cite.textContent!.includes(s.quote))!;
    const query = new URLSearchParams(first.querySelector("a")!.getAttribute("href")!.split("?")[1]);
    expect(Object.fromEntries(query)).toEqual({
      type: source.source_type,
      id: source.id,
      unit: source.locator.unit,
      value: source.locator.value,
      q: source.quote,
      tx: source.transaction_id ?? "",
    });
    // The source panel carries the same link for the citation it shows.
    fireEvent.click(cite);
    const side = screen.getByRole("complementary", { name: "Source panel" });
    expect((within(side).getByRole("link", { name: LINK }) as HTMLAnchorElement).getAttribute("href")).toBe(first.querySelector("a")!.getAttribute("href"));
  });

  it("offers no link where no server is behind the page", () => {
    render(<App initialRun={loadEdgeRun()} />);
    fireEvent.click(tab("Case files"));
    const panel = screen.getByRole("tabpanel");
    expect(within(panel).queryByRole("link", { name: LINK })).toBeNull();
    expect(panel.querySelector(".cite-with-original")).toBeNull();
    fireEvent.click(panel.querySelector(".proofchain button.cite")!);
    expect(within(screen.getByRole("complementary", { name: "Source panel" })).queryByRole("link", { name: LINK })).toBeNull();
  });
});

describe("App on a larger run", () => {
  it("renders every view and narrows the network instead of drawing thousands of lines", () => {
    const run = bigRun(90, 30);
    render(<App initialRun={run} />);
    expect(screen.queryByText(/does not reproduce person_case_links/)).toBeNull();
    // 2,700 user-vendor pairs: the default selection is the users with a finding, capped at 120 lines.
    expect(screen.getByRole("button", { name: /^All relations \(2793\)/ }).getAttribute("aria-pressed")).toBe("false");
    expect(screen.getByRole("button", { name: /^Users with a finding/ }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText(/120 of them are drawn/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^Between users \(91\)/ }));
    expect(screen.getByText(/91 of them are drawn/)).toBeTruthy();
    for (const name of TAB_NAMES) {
      fireEvent.click(tab(name));
      expect(screen.queryByText(/could not be rendered/)).toBeNull();
    }
    fireEvent.click(tab("Case files"));
    fireEvent.change(screen.getByLabelText("Find a person"), { target: { value: "EMP-90042" } });
    expect(screen.getAllByText("Synthetic Person 0042").length).toBe(1);
  });
});

describe("App on a run whose event log does not reproduce the final state", () => {
  it("says so on every view and still shows the link from the run file at the last step", () => {
    const run = loadFixture();
    run.events = run.events.filter((e) => e.person_id !== "P-BETA");
    render(<App initialRun={run} />);
    expect(screen.getByText(/does not reproduce person_case_links: 1 difference/)).toBeTruthy();
    expect(screen.getByText(/no event names this person and case/)).toBeTruthy();
    expect(screen.getByText("not in the event log")).toBeTruthy();
    fireEvent.change(slider(), { target: { value: "3" } });
    expect(screen.queryByText("not in the event log")).toBeNull();
  });
});

describe("App on schema-valid extremes", () => {
  it("renders a run without events: nothing replayed, the links shown from the run file and marked", () => {
    const run = loadFixture();
    run.events = [];
    render(<App initialRun={run} />);
    expect(screen.getByText("Step 0 of 0")).toBeTruthy();
    expect(screen.getByText(/does not reproduce person_case_links: 2 differences/)).toBeTruthy();
    expect(screen.getAllByText("not in the event log").length).toBe(2);
    walkAllViews(run);
    fireEvent.click(tab("Case files"));
    expect(screen.getByText("Not in the event log")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /open calculation/ }));
    expect(screen.getByLabelText("Product of the odds").textContent).toBe("0.05 × 20 × 10 = 10");
  });

  it("renders an empty run", () => {
    const run: Run = {
      contract_version: "0",
      dataset: { name: "empty-synthetic", synthetic: true, generated_at: "2026-03-03T08:00:00+0100" },
      materiality: null,
      thresholds: { accuse_min_probability: 0.9, accuse_min_proof_level: 3 },
      persons: [],
      users: [],
      cases: [],
      signals: [],
      evidence: [],
      person_case_links: [],
      request_ledger: [],
      request_cap: 0,
      next_requests: [],
      events: [],
      relations: [],
    };
    render(<App initialRun={run} />);
    expect(screen.queryByText(/does not reproduce person_case_links/)).toBeNull();
    walkAllViews(run);
    fireEvent.click(tab("Report"));
    expect(screen.getByLabelText("Report preview (Markdown)").textContent).toContain("No person is linked to a case at this step.");
  });
});

describe("loading another run file", () => {
  const fileInput = () => document.querySelector('input[type="file"]') as HTMLInputElement;

  it("loads a run through the file picker and keeps the current run when a file is not usable", async () => {
    render(<App initialRun={loadFixture()} />);
    const edge = new File([JSON.stringify(loadEdgeRun())], "edge.json", { type: "application/json" });
    fireEvent.change(fileInput(), { target: { files: [edge] } });
    expect(await screen.findByText("edge-synthetic")).toBeTruthy();
    expect(screen.getByText("Step 37 of 37")).toBeTruthy();
    expect(screen.getByText("edge.json")).toBeTruthy();

    // A file that passes the top-level check but has a malformed item must not take the page down.
    const broken = loadFixture();
    delete (broken.signals[0] as Partial<Run["signals"][number]>).exoneration_test;
    fireEvent.change(fileInput(), { target: { files: [new File([JSON.stringify(broken)], "broken.json")] } });
    expect(await screen.findByText(/The file was not loaded; the previous run is still shown/)).toBeTruthy();
    expect(screen.getByText(/does not follow data contract v0 and cannot be replayed/)).toBeTruthy();
    expect(screen.getByText("edge-synthetic")).toBeTruthy();

    fireEvent.change(fileInput(), { target: { files: [new File(["not json"], "notes.txt")] } });
    expect(await screen.findByText(/notes\.txt was not loaded/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/was not loaded/)).toBeNull();
  });

  it("loads a run dropped on the page", async () => {
    render(<App initialRun={loadFixture()} />);
    const file = new File([JSON.stringify(loadEdgeRun())], "dropped.json", { type: "application/json" });
    const dataTransfer = { types: ["Files"], files: [file] };
    fireEvent.dragOver(window, { dataTransfer });
    expect(screen.getByText("Drop the run file to load it")).toBeTruthy();
    fireEvent.drop(window, { dataTransfer });
    expect(await screen.findByText("dropped.json")).toBeTruthy();
    expect(screen.queryByText("Drop the run file to load it")).toBeNull();
    expect(screen.getByText("Step 37 of 37")).toBeTruthy();
  });
});

describe("exports", () => {
  it("writes the report as HTML and Markdown and the decisions as JSON, in the browser", async () => {
    const blobs: Blob[] = [];
    const names: string[] = [];
    const urlStatics = URL as unknown as { createObjectURL?: unknown; revokeObjectURL?: unknown };
    const saved = { create: urlStatics.createObjectURL, revoke: urlStatics.revokeObjectURL };
    urlStatics.createObjectURL = (blob: Blob) => {
      blobs.push(blob);
      return "blob:test";
    };
    urlStatics.revokeObjectURL = () => undefined;
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download);
    });
    try {
      render(<App initialRun={loadEdgeRun()} />);
      fireEvent.change(screen.getByLabelText(/^Auditor/), { target: { value: "M. H." } });
      fireEvent.click(tab("Case files"));
      fireEvent.click(record());
      fireEvent.click(screen.getAllByRole("button", { name: /Accept evidence/ }).at(-1)!);
      fireEvent.click(tab("Report"));
      fireEvent.click(screen.getByRole("button", { name: "Report as HTML" }));
      fireEvent.click(screen.getByRole("button", { name: "Report as Markdown" }));
      fireEvent.click(screen.getByRole("button", { name: "Auditor decisions as JSON" }));
      expect(names).toEqual([
        "paper-trail-report-edge-synthetic.html",
        "paper-trail-report-edge-synthetic.md",
        "paper-trail-decisions-edge-synthetic.json",
      ]);
      const [html, md, json] = await Promise.all(blobs.map((b) => b.text()));
      expect(html!.startsWith("<!doctype html>")).toBe(true);
      expect(html).toContain("Example Person Alpha (EMP-0001)");
      expect(html).not.toMatch(/<script|<link|src=|href=/);
      expect(md).toContain("# Paper Trail: investigation report");
      expect(md).toContain("accepted by M. H.");
      const decisions = JSON.parse(json!) as { kind: string; decisions: { evidence_id: string | null; origin: string; by: string }[] };
      expect(decisions.kind).toBe("paper-trail-auditor-decisions");
      expect(decisions.decisions.filter((d) => d.origin === "session")).toEqual([expect.objectContaining({ evidence_id: "E-6", by: "M. H." })]);
      expect(decisions.decisions.filter((d) => d.origin === "run_file").length).toBe(3);
    } finally {
      click.mockRestore();
      urlStatics.createObjectURL = saved.create;
      urlStatics.revokeObjectURL = saved.revoke;
    }
  });
});

describe("App without a run", () => {
  it("explains a failed load and offers the file picker", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 404, text: async () => "" }));
    render(<App />);
    expect(await screen.findByText("No run file is loaded.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Load run file" })).toBeTruthy();
    vi.unstubAllGlobals();
  });

  it("loads the default run from the file next to the page and nothing else", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, text: async () => JSON.stringify(loadFixture()) });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    expect(await screen.findByText("Step 12 of 12")).toBeTruthy();
    expect(fetchMock.mock.calls.map((c) => c[0])).toEqual(["./run.json"]);
    vi.unstubAllGlobals();
  });
});
