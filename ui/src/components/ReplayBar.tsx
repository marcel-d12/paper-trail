// Replay bar, always on screen: the state everywhere is the event log replayed up to this step.

import { useApp } from "../app-context";
import { EVENT_LABEL, fmtTs, label } from "../lib/format";

export function ReplayBar({
  playing,
  onPlayingChange,
  speed,
  onSpeedChange,
}: {
  playing: boolean;
  onPlayingChange: (playing: boolean) => void;
  speed: number;
  onSpeedChange: (speed: number) => void;
}) {
  const { view, goToStep } = useApp();
  const { step, total, current } = view.state;
  const atEnd = step >= total;
  const person = current?.person_id ? (view.index.persons.get(current.person_id)?.name ?? current.person_id) : null;

  return (
    <footer className="replay" aria-label="Replay of the event log">
      <div className="replay-controls">
        <button type="button" className="btn" onClick={() => goToStep(0)} disabled={step === 0} aria-label="First step" title="Before the first event">
          ⏮
        </button>
        <button type="button" className="btn" onClick={() => goToStep(step - 1)} disabled={step === 0} aria-label="Step back" title="One step back">
          ◀
        </button>
        <button
          type="button"
          className="btn primary"
          style={{ minWidth: 84 }}
          onClick={() => {
            if (!playing && atEnd) goToStep(0);
            onPlayingChange(!playing);
          }}
          disabled={total === 0}
          aria-pressed={playing}
        >
          {playing ? "⏸ Pause" : atEnd ? "↺ Replay" : "▶ Play"}
        </button>
        <button type="button" className="btn" onClick={() => goToStep(step + 1)} disabled={atEnd} aria-label="Step forward" title="One step forward">
          ▶
        </button>
        <button type="button" className="btn" onClick={() => goToStep(total)} disabled={atEnd} aria-label="Last step" title="Final state">
          ⏭
        </button>
        <label className="small muted" style={{ marginLeft: 6 }}>
          <span className="sr-only">Replay speed</span>
          <select value={speed} onChange={(e) => onSpeedChange(Number(e.target.value))} aria-label="Replay speed" style={{ padding: "4px 4px", border: "1px solid var(--line-strong)", borderRadius: 6, background: "var(--surface)" }}>
            <option value={0.5}>0.5×</option>
            <option value={1}>1×</option>
            <option value={2}>2×</option>
            <option value={4}>4×</option>
          </select>
        </label>
      </div>
      <div className="replay-slider">
        <input
          type="range"
          min={0}
          max={total}
          step={1}
          value={step}
          onChange={(e) => goToStep(Number(e.target.value))}
          aria-label="Replay step"
          aria-valuetext={`Step ${step} of ${total}`}
        />
        <div className="step-label">
          <span>
            <strong>
              Step {step} of {total}
            </strong>
          </span>
          <span>{atEnd ? "final state" : "replay: not the final state"}</span>
        </div>
      </div>
      <div className="replay-event" aria-live="off">
        {current ? (
          <>
            <div className="line1">
              <span className="tag strong">{label(EVENT_LABEL, current.type)}</span>
              <span className="num">seq {current.seq}</span>
              <span>{fmtTs(current.ts)}</span>
              {person && <span>{person}</span>}
              {current.case_id && <span className="mono">{current.case_id}</span>}
            </div>
            <div className="line2" title={current.summary}>
              {current.summary}
            </div>
          </>
        ) : (
          <>
            <div className="line1">
              <span className="tag">Start</span>
            </div>
            <div className="line2">{total === 0 ? "The run file has no events." : "Before the first event: nothing has been found yet."}</div>
          </>
        )}
      </div>
    </footer>
  );
}
