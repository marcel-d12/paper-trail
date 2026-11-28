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
  window.history.replaceState(null, "", "#overview");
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
    // Prior odds times the named ratios, as in the run file.
    expect(within(panel).getByLabelText("Product of the odds").textContent).toBe("0.05 × 20 × 10 = 10");
    expect(within(panel).getByText(/agrees with the engine's figure/)).toBeTruthy();
    // Amount formula: net, VAT and gross apart.
    expect(within(panel).getByText("10,000.00 EUR")).toBeTruthy();
    expect(within(panel).getByText("1,900.00 EUR")).toBeTruthy();
    expect(within(panel).getByText("11,900.00 EUR")).toBeTruthy();
    expect(within(panel).getByText("The sum of the cited lines equals the net amount.")).toBeTruthy();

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
    expect(within(screen.getByRole("tabpanel")).getByText("not defined (cost 0)")).toBeTruthy();

    fireEvent.click(tab("Cleared and errors"));
    const cleared = screen.getByRole("tabpanel");
    expect(within(cleared).getByText("Scrapping documented and signed by two persons.")).toBeTruthy();
    expect(within(cleared).getByText(/Posting to the wrong period/)).toBeTruthy();

    fireEvent.click(tab("Case files"));
    const cases = screen.getByRole("tabpanel");
    expect(within(cases).getByRole("heading", { name: "Example Person Alpha" })).toBeTruthy();
    expect(within(cases).getAllByText("Accused").length).toBeGreaterThan(0);
    expect(within(cases).getAllByText("no citation in run file").length).toBeGreaterThan(0);
    expect(within(cases).getByText(/does not count for this person/)).toBeTruthy();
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
