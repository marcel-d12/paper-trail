// Runs written by the engine's own exporter (engine/export.py on main, commit f65a4c9) from the
// synthetic inputs of its tests: all names and amounts invented. They pin down what the exporter
// really writes: one timestamp for every event, requests without a person, proof steps, the
// factors of the expected gain, a person named only in the documents.

import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { gainCheck } from "./lib/calc";
import { checkRun } from "./lib/load";
import { buildIndex } from "./lib/model";
import { compareWithFinal, computeCurve, replay } from "./lib/replay";
import type { Run } from "./types";

const here = dirname(fileURLToPath(import.meta.url));
const load = (name: string) => JSON.parse(readFileSync(resolve(here, "test/engine", name), "utf8")) as Run;
const TABS = ["Overview", "Case files", "Next request", "Request ledger", "Event log", "Cleared and errors", "Report"];

// Opening a case file writes `?person=` and `?case=` to the address bar: every test starts from a clean address.
beforeEach(() => window.history.replaceState(null, "", "/"));
afterEach(cleanup);

describe.each(["engine-proven.json", "engine-half.json", "engine-named.json"])("exporter run %s", (name) => {
  const run = load(name);

  it("is accepted, replays to person_case_links and resolves every reference", () => {
    expect(checkRun(run).ok).toBe(true);
    const state = replay(run, run.events.length);
    expect(compareWithFinal(run, state)).toEqual([]);
    expect(state.warnings).toEqual([]);
    expect(buildIndex(run).referenceProblems).toEqual([]);
    // Every proposal's score is reproduced by the factors next to it.
    for (const request of run.next_requests) expect(gainCheck(request)).toMatchObject({ formula: "expected_persons", matches: true });
  });

  it("renders every view at every step without console errors", () => {
    const errors = vi.spyOn(console, "error");
    render(<App initialRun={run} />);
    expect(screen.queryByText(/does not reproduce person_case_links/)).toBeNull();
    for (const tab of TABS) {
      fireEvent.click(screen.getByRole("tab", { name: new RegExp(`^${tab}`) }));
      for (let step = 0; step <= run.events.length; step++) {
        fireEvent.change(screen.getByRole("slider", { name: "Replay step" }), { target: { value: String(step) } });
        expect(screen.queryByText(/could not be rendered/)).toBeNull();
      }
    }
    expect(errors.mock.calls).toEqual([]);
  });
});

describe("what the exporter's runs show", () => {
  it("counts the proven person from the request whose documents prove it", () => {
    const run = load("engine-proven.json");
    expect(computeCurve(run).points.map((p) => [p.requests, p.found])).toEqual([
      [0, 0],
      [1, 1],
    ]);
    const proven = replay(run, run.events.length).links.find((l) => l.status === "ready_to_accuse")!;
    expect(proven.proof_steps.map((s) => s.level)).toEqual([1, 2, 3, 4]);
    // The documents are cited by transaction, which is what ties the finding to its request.
    const documents = run.evidence.filter((e) => e.kind === "requested_document");
    expect(documents.length).toBeGreaterThan(0);
    expect(documents.every((e) => e.source.transaction_id !== null)).toBe(true);
  });

  it("shows a follow-up proposal with its factors and the engine's remark on the proof level", () => {
    render(<App initialRun={load("engine-half.json")} />);
    fireEvent.click(screen.getByRole("tab", { name: /^Next request/ }));
    const next = screen.getByRole("tabpanel");
    expect(within(next).getAllByText("follow-up").length).toBeGreaterThan(0);
    expect(within(next).getByText(/= \(expected persons [\d.]+ \+ optimism bonus [\d.]+\) × damage weight [\d.]+/)).toBeTruthy();
    expect(within(next).queryByText(/do not reproduce this score/)).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: /^Case files/ }));
    fireEvent.click(within(screen.getByRole("navigation", { name: "Persons" })).getByRole("button", { name: /Example Person One/ }));
    expect(screen.getByText(/Capped at level 2/)).toBeTruthy();
  });

  it("gives a person named only in the documents a link from the document_read event on", () => {
    const run = load("engine-named.json");
    const first = run.events.findIndex((e) => e.person_id === "U2");
    expect(run.events[first]!.type).toBe("document_read");
    expect(replay(run, first).links.some((l) => l.person_id === "U2")).toBe(false);
    expect(replay(run, first + 1).links.find((l) => l.person_id === "U2")).toMatchObject({ status: "candidate", proof_level: 0 });
    expect(replay(run, run.events.length).links.find((l) => l.person_id === "U2")!.proof_level).toBe(4);
  });
});
