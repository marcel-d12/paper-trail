// The engine's event log. The whole UI is a replay of this list up to the chosen step; selecting
// a row moves the replay there.

import { useMemo, useState } from "react";
import { useApp } from "../app-context";
import { EVENT_LABEL, fmtNum, fmtPct, fmtTs, humanize, label } from "../lib/format";
import type { RunEvent } from "../types";
import { Card, Empty, PersonLink, RefChips } from "./bits";

/** How many rows are rendered around the current step when the log is long. */
const WINDOW = 400;

function dataText(event: RunEvent): string {
  const d = event.data;
  switch (event.type) {
    case "probability_changed":
      return `${typeof d.likelihood_ratio === "string" ? humanize(d.likelihood_ratio) : "ratio"}: ${fmtPct(typeof d.from === "number" ? d.from : null)} → ${fmtPct(typeof d.to === "number" ? d.to : null)}`;
    case "proof_level_changed":
      return `level ${fmtNum(typeof d.from === "number" ? d.from : null)} → ${fmtNum(typeof d.to === "number" ? d.to : null)}`;
    case "person_cleared":
      return typeof d.reason === "string" ? `reason: ${d.reason}` : "";
    case "auditor_decision":
      return typeof d.verdict === "string" ? `verdict: ${d.verdict}` : "";
    default: {
      const keys = Object.keys(d);
      return keys.length === 0 ? "" : keys.map((k) => `${k}: ${typeof d[k] === "object" ? JSON.stringify(d[k]) : String(d[k])}`).join(", ");
    }
  }
}

export function EventsView() {
  const { view, goToStep } = useApp();
  const events = view.index.prepared.events;
  const [type, setType] = useState("all");
  const [personId, setPersonId] = useState("all");

  const types = useMemo(() => [...new Set(events.map((e) => e.type))], [events]);
  const persons = useMemo(() => [...new Set(events.map((e) => e.person_id).filter((id): id is string => id !== null))], [events]);

  const rows = events
    .map((event, i) => ({ event, step: i + 1 }))
    .filter(({ event }) => (type === "all" || event.type === type) && (personId === "all" || event.person_id === personId));
  // Long logs: render a window around the current step instead of every row.
  const currentIndex = Math.max(0, rows.findIndex((r) => r.step >= view.state.step));
  const start = rows.length > WINDOW ? Math.max(0, Math.min(rows.length - WINDOW, currentIndex - WINDOW / 2)) : 0;
  const shown = rows.slice(start, start + WINDOW);

  return (
    <div>
      <div className="view-head">
        <h2>Event log</h2>
        <p>
          The engine appends one event per step: signal found, request made, document read, probability changed, person
          accused or cleared. The state on every screen is this log replayed up to step {view.state.step} of {view.state.total}.
        </p>
      </div>
      <Card>
        <div className="filters">
          <label>
            Event{" "}
            <select value={type} onChange={(e) => setType(e.target.value)}>
              <option value="all">all types</option>
              {types.map((t) => (
                <option key={t} value={t}>
                  {label(EVENT_LABEL, t)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Person{" "}
            <select value={personId} onChange={(e) => setPersonId(e.target.value)}>
              <option value="all">all persons</option>
              {persons.map((id) => (
                <option key={id} value={id}>
                  {view.index.persons.get(id)?.name ?? id}
                </option>
              ))}
            </select>
          </label>
          <span>
            {rows.length} of {events.length} events
            {rows.length > shown.length && `; rows ${start + 1} to ${start + shown.length} shown around the current step`}
          </span>
          <button type="button" className="btn small" onClick={() => goToStep(0)}>
            Before the first event
          </button>
        </div>
        {events.length === 0 ? (
          <Empty>The run file has no events.</Empty>
        ) : (
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th className="r">Step</th>
                  <th className="r">Seq</th>
                  <th>Time</th>
                  <th>Event</th>
                  <th>Person</th>
                  <th>Case</th>
                  <th>Summary</th>
                  <th>Change</th>
                  <th>Refs</th>
                </tr>
              </thead>
              <tbody>
                {shown.map(({ event, step }) => (
                  <tr
                    key={step}
                    className={`clickable${step === view.state.step ? " current" : ""}${step > view.state.step ? " future" : ""}`}
                    onClick={() => goToStep(step)}
                    aria-current={step === view.state.step ? "step" : undefined}
                    title={step > view.state.step ? "Not yet applied; select to replay to this step" : "Select to replay to this step"}
                  >
                    <td className="r">{step}</td>
                    <td className="r">{event.seq}</td>
                    <td className="nowrap">{fmtTs(event.ts)}</td>
                    <td className="nowrap">
                      <strong>{label(EVENT_LABEL, event.type)}</strong>
                    </td>
                    <td>{event.person_id === null ? <span className="muted">none</span> : <PersonLink personId={event.person_id} caseId={event.case_id ?? undefined} />}</td>
                    <td className="mono">{event.case_id ?? ""}</td>
                    <td>{event.summary}</td>
                    <td className="small">{dataText(event)}</td>
                    <td>
                      <RefChips ids={event.refs} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
