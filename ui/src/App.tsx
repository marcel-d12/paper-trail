// Paper Trail UI: one page over one run file. The state on every view is the engine's event log
// replayed up to the chosen step; the auditor's decisions are layered on top and never change an
// engine figure. There is no backend and no network access beyond loading the run file that sits
// next to the page.

import { Component, useCallback, useEffect, useMemo, useRef, useState, type ErrorInfo, type ReactNode } from "react";
import { AppContext, type AppState, type PanelTarget, type TabId } from "./app-context";
import { CaseFile } from "./components/CaseFile";
import { ClearedView } from "./components/ClearedView";
import { EventsView } from "./components/EventsView";
import { NextRequests } from "./components/NextRequests";
import { Overview } from "./components/Overview";
import { ReplayBar } from "./components/ReplayBar";
import { ReportView } from "./components/ReportView";
import { RequestLedger } from "./components/RequestLedger";
import { SourcePanel } from "./components/SourcePanel";
import { BrandMark } from "./components/bits";
import { loadSessionDecisions, saveSessionDecisions, type SessionDecisions, type SessionVerdict } from "./lib/decisions";
import { fmtTs, nowStamp, plural } from "./lib/format";
import { fetchRun, parseRunText, runUrlFromQuery } from "./lib/load";
import { buildView, caseVisible, personsWithLinks, requestBudget } from "./lib/view";
import type { RelationTargetType, Run, Source } from "./types";

const TABS: { id: TabId; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "cases", label: "Case files" },
  { id: "next", label: "Next request" },
  { id: "ledger", label: "Request ledger" },
  { id: "events", label: "Event log" },
  { id: "cleared", label: "Cleared and errors" },
  { id: "report", label: "Report" },
];

type Theme = "light" | "dark";

function readStored(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStored(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Storage may be unavailable; the setting then lasts for this page view only.
  }
}

function initialTheme(): Theme {
  // `?theme=dark` or `?theme=light` wins, e.g. to match the projector before a demo.
  const fromQuery = new URLSearchParams(window.location.search).get("theme");
  if (fromQuery === "light" || fromQuery === "dark") return fromQuery;
  const stored = readStored("paper-trail:theme");
  if (stored === "light" || stored === "dark") return stored;
  const prefersDark = typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
  return prefersDark ? "dark" : "light";
}

type Accent = "amber" | "green";

function initialAccent(): Accent {
  // `?accent=green` or `?accent=amber` wins; otherwise the look chosen last time.
  const fromQuery = new URLSearchParams(window.location.search).get("accent");
  if (fromQuery === "amber" || fromQuery === "green") return fromQuery;
  return readStored("paper-trail:accent") === "amber" ? "amber" : "green"; // green is the default look (Marcel, 28 Nov)
}

/** `?person=<person ID>&case=<case ID>` opens that case file directly, e.g. for a recording. */
function initialSelection(): { personId: string | null; caseId: string | null } {
  const query = new URLSearchParams(window.location.search);
  return { personId: query.get("person"), caseId: query.get("case") };
}

/** Keeps `?person=` and `?case=` in the address bar in step with the open case file, so that the link can be shared. */
function writeSelection(personId: string | null, caseId: string | null): void {
  try {
    const url = new URL(window.location.href);
    if (personId === null) url.searchParams.delete("person");
    else url.searchParams.set("person", personId);
    if (personId === null || caseId === null) url.searchParams.delete("case");
    else url.searchParams.set("case", caseId);
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  } catch {
    // The address bar is a convenience only.
  }
}

function initialTab(): TabId {
  const hash = window.location.hash.replace(/^#/, "");
  return TABS.some((t) => t.id === hash) ? (hash as TabId) : "overview";
}

/** Keeps one broken view (for example a run file that does not follow the contract) from blanking the page. */
class ViewBoundary extends Component<{ resetKey: string; children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("View failed to render", error, info.componentStack);
  }

  componentDidUpdate(previous: { resetKey: string }) {
    if (previous.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    if (this.state.error) {
      return (
        <div className="banner warn">
          <div>
            <div className="banner-title">This view could not be rendered from the run file.</div>
            {this.state.error.message}. The file probably does not follow data contract v0; validate it against
            contract/schema.json, or load another file.
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function DataChecks({ title, items, warn }: { title: string; items: string[]; warn: boolean }) {
  if (items.length === 0) return null;
  return (
    <div className={warn ? "banner warn" : "banner"} role={warn ? "alert" : undefined}>
      <details style={{ flex: 1, minWidth: 0 }} open={warn}>
        <summary style={{ cursor: "pointer" }}>
          <span className="banner-title">{title}</span>
        </summary>
        <ul>
          {items.slice(0, 50).map((item, i) => (
            <li key={i}>{item}</li>
          ))}
          {items.length > 50 && <li>… and {items.length - 50} more.</li>}
        </ul>
      </details>
    </div>
  );
}

export function App({ initialRun }: { initialRun?: Run }) {
  const [run, setRun] = useState<Run | null>(initialRun ?? null);
  const [fileName, setFileName] = useState<string>(initialRun ? "provided run" : "run.json");
  const [loadErrors, setLoadErrors] = useState<string[] | null>(null);
  const [loading, setLoading] = useState(!initialRun);
  const [step, setStep] = useState<number>(initialRun ? initialRun.events.length : 0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [tab, setTab] = useState<TabId>(initialTab);
  const [selectedPersonId, setSelectedPersonId] = useState<string | null>(() => initialSelection().personId);
  const [focusCase, setFocusCase] = useState<{ caseId: string; nonce: number } | null>(() => {
    const { personId, caseId } = initialSelection();
    return personId !== null && caseId !== null ? { caseId, nonce: 0 } : null;
  });
  const [accent, setAccent] = useState<Accent>(initialAccent);
  const [panel, setPanel] = useState<PanelTarget[]>([]);
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [auditor, setAuditor] = useState<string>(() => readStored("paper-trail:auditor") ?? "");
  const [session, setSession] = useState<SessionDecisions>(() => (initialRun ? loadSessionDecisions(initialRun) : {}));
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const adoptRun = useCallback((next: Run, name: string, keepSelection = false) => {
    setRun(next);
    setFileName(name);
    setLoadErrors(null);
    setStep(next.events.length);
    setPlaying(false);
    if (!keepSelection) {
      setSelectedPersonId(null);
      setFocusCase(null);
      writeSelection(null, null);
    }
    setPanel([]);
    setSession(loadSessionDecisions(next));
  }, []);

  // Default run: the file served next to the page (run.json, or the file named by ?run=).
  useEffect(() => {
    if (initialRun) return;
    let cancelled = false;
    const url = runUrlFromQuery(window.location.search);
    void fetchRun(url).then((result) => {
      if (cancelled) return;
      setLoading(false);
      if (result.ok) adoptRun(result.run, url.replace(/^\.\//, ""), true);
      else setLoadErrors(result.errors);
    });
    return () => {
      cancelled = true;
    };
  }, [initialRun, adoptRun]);

  const loadFile = useCallback(
    async (file: File) => {
      const result = parseRunText(await file.text());
      if (result.ok) adoptRun(result.run, file.name);
      else setLoadErrors([`${file.name} was not loaded.`, ...result.errors]);
    },
    [adoptRun],
  );

  // Drop a run file anywhere on the page.
  useEffect(() => {
    const hasFiles = (event: DragEvent) => Array.from(event.dataTransfer?.types ?? []).includes("Files");
    const onOver = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      setDragging(true);
    };
    const onLeave = (event: DragEvent) => {
      if (event.relatedTarget === null) setDragging(false);
    };
    const onDrop = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      setDragging(false);
      const file = event.dataTransfer?.files[0];
      if (file) void loadFile(file);
    };
    window.addEventListener("dragover", onOver);
    window.addEventListener("dragleave", onLeave);
    window.addEventListener("drop", onDrop);
    return () => {
      window.removeEventListener("dragover", onOver);
      window.removeEventListener("dragleave", onLeave);
      window.removeEventListener("drop", onDrop);
    };
  }, [loadFile]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    writeStored("paper-trail:theme", theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.dataset.accent = accent;
    writeStored("paper-trail:accent", accent);
  }, [accent]);

  useEffect(() => {
    if (run) saveSessionDecisions(run, session);
  }, [run, session]);

  const total = run ? run.events.length : 0;

  // Play: one step per tick, stop at the last step.
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => setStep((s) => Math.min(total, s + 1)), 1000 / speed);
    return () => window.clearInterval(timer);
  }, [playing, speed, total]);
  useEffect(() => {
    if (playing && step >= total) setPlaying(false);
  }, [playing, step, total]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPanel([]);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const goToTab = useCallback((next: TabId) => {
    setTab(next);
    try {
      window.history.replaceState(null, "", `#${next}`);
    } catch {
      // The address bar is a convenience only.
    }
  }, []);

  const view = useMemo(() => (run ? buildView(run, step) : null), [run, step]);

  const context = useMemo<AppState | null>(() => {
    if (!view) return null;
    return {
      view,
      session,
      auditor,
      selectedPersonId,
      openSource: (source: Source) => setPanel((stack) => [...stack, { kind: "source", source }]),
      openRef: (id: string) => setPanel((stack) => [...stack, { kind: "ref", id }]),
      openRelation: (from_user_id: string, to_type: RelationTargetType, to_id: string) =>
        setPanel((stack) => [...stack, { kind: "relation", from_user_id, to_type, to_id }]),
      openPerson: (personId: string, caseId?: string) => {
        setSelectedPersonId(personId);
        setFocusCase(caseId === undefined ? null : { caseId, nonce: Date.now() });
        writeSelection(personId, caseId ?? null);
        goToTab("cases");
        if (caseId === undefined && typeof window.scrollTo === "function") {
          try {
            window.scrollTo({ top: 0 });
          } catch {
            // Not available in every environment; the view still changes.
          }
        }
      },
      goToStep: (next: number) => {
        setPlaying(false);
        setStep(Math.max(0, Math.min(view.state.total, Math.trunc(next))));
      },
      goToTab,
      decide: (key: string, verdict: SessionVerdict | null, note?: string | null) =>
        setSession((previous) => {
          const next = { ...previous };
          if (verdict === null) delete next[key];
          else next[key] = { verdict, by: auditor.trim() || "auditor", ts: nowStamp(), note: note ?? null };
          return next;
        }),
    };
  }, [view, session, auditor, selectedPersonId, goToTab]);

  const fileControls = (
    <>
      <input
        ref={fileInput}
        type="file"
        accept=".json,application/json"
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) void loadFile(file);
          event.target.value = "";
        }}
      />
      <button type="button" className="btn" onClick={() => fileInput.current?.click()}>
        Load run file
      </button>
    </>
  );

  if (!view || !context || !run) {
    return (
      <div className="start">
        <h1 className="start-brand">
          <BrandMark size={34} /> Paper Trail
        </h1>
        <p>AI supports. Auditors decide.</p>
        {loading ? (
          <p>Loading the run file …</p>
        ) : (
          <>
            {loadErrors && (
              <div className="banner warn" role="alert">
                <div>
                  <div className="banner-title">No run file is loaded.</div>
                  <ul>
                    {loadErrors.map((error, i) => (
                      <li key={i}>{error}</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
            <p>Load a run file written by the engine (data contract v0), or drop it anywhere on this page.</p>
            {fileControls}
          </>
        )}
        {dragging && <div className="drop-overlay">Drop the run file to load it</div>}
      </div>
    );
  }

  const budget = requestBudget(view);
  const clearedCount =
    view.links.filter((l) => l.status === "cleared").length +
    run.cases.filter((c) => c.queue === "error_no_benefit" && caseVisible(view, c)).length;
  const counts: Partial<Record<TabId, string>> = {
    cases: String(personsWithLinks(view).length),
    next: String(view.state.next_requests.length),
    ledger: `${budget.counted.length}/${budget.cap}`,
    events: `${view.state.step}/${view.state.total}`,
    cleared: String(clearedCount),
  };
  const checks = [...view.state.warnings, ...view.index.referenceProblems];

  return (
    <AppContext.Provider value={context}>
      <div className={panel.length > 0 ? "app panel-open" : "app"}>
        <header className="topbar">
          <div className="topbar-inner">
            <div className="brand">
              <BrandMark />
              <h1>Paper Trail</h1>
              <span className="motto">AI supports. Auditors decide.</span>
            </div>
            <div className="dataset">
              <span>
                Run <strong>{run.dataset.name}</strong>
              </span>
              {run.dataset.synthetic && <span className="tag strong">synthetic data</span>}
              <span>generated {fmtTs(run.dataset.generated_at)}</span>
              <span>
                file <span className="mono">{fileName}</span>
              </span>
            </div>
            <div className="topbar-actions">
              <label className="auditor-field">
                Auditor
                <input
                  type="text"
                  value={auditor}
                  placeholder="name or initials"
                  onChange={(event) => {
                    setAuditor(event.target.value);
                    writeStored("paper-trail:auditor", event.target.value);
                  }}
                />
              </label>
              {fileControls}
              <button
                type="button"
                className="btn"
                onClick={() => setAccent(accent === "green" ? "amber" : "green")}
                aria-label={`Switch to the ${accent === "green" ? "amber" : "green"} accent`}
                title="Two looks: amber or green accent"
              >
                {accent === "green" ? "Amber accent" : "Green accent"}
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
                aria-label={`Switch to the ${theme === "dark" ? "light" : "dark"} theme`}
              >
                {theme === "dark" ? "Light theme" : "Dark theme"}
              </button>
            </div>
          </div>
        </header>

        <nav className="tabs" aria-label="Views">
          <div className="tabs-inner" role="tablist">
            {TABS.map((t) => (
              <button key={t.id} type="button" role="tab" id={`tab-${t.id}`} className="tab" aria-selected={tab === t.id} onClick={() => goToTab(t.id)}>
                {t.label}
                {counts[t.id] !== undefined && <span className="count">{counts[t.id]}</span>}
              </button>
            ))}
          </div>
        </nav>

        <main className="main" role="tabpanel" aria-labelledby={`tab-${tab}`}>
          {loadErrors && (
            <div className="banner warn" role="alert">
              <div>
                <div className="banner-title">The file was not loaded; the previous run is still shown.</div>
                <ul>
                  {loadErrors.map((error, i) => (
                    <li key={i}>{error}</li>
                  ))}
                </ul>
              </div>
              <span className="spacer" />
              <button type="button" className="btn small" onClick={() => setLoadErrors(null)}>
                Dismiss
              </button>
            </div>
          )}
          <DataChecks
            warn
            title={`The event log does not reproduce person_case_links: ${plural(view.finalDiffs.length, "difference")}. The views show the replay; the differences are listed here.`}
            items={view.finalDiffs}
          />
          <DataChecks warn={false} title={`Data checks: ${plural(checks.length, "note")} on the run file`} items={checks} />

          <ViewBoundary resetKey={`${fileName}:${run.dataset.generated_at}:${tab}:${view.state.step}`}>
            {tab === "overview" && <Overview />}
            {tab === "cases" && <CaseFile focus={focusCase} />}
            {tab === "next" && <NextRequests />}
            {tab === "ledger" && <RequestLedger />}
            {tab === "events" && <EventsView />}
            {tab === "cleared" && <ClearedView />}
            {tab === "report" && <ReportView />}
          </ViewBoundary>
        </main>

        {panel.length > 0 && (
          <ViewBoundary resetKey={`panel:${panel.length}:${view.state.step}`}>
            <SourcePanel stack={panel} onBack={() => setPanel((stack) => stack.slice(0, -1))} onClose={() => setPanel([])} />
          </ViewBoundary>
        )}
        <ReplayBar playing={playing} onPlayingChange={setPlaying} speed={speed} onSpeedChange={setSpeed} />
        {dragging && <div className="drop-overlay">Drop the run file to load it</div>}
      </div>
    </AppContext.Provider>
  );
}
