// "Persons found vs requests", computed from the event log: x is the number of counted document
// requests; y is the number of persons with a case that meets both thresholds (and, as a second
// line, the number accused). How a person is tied to a request is described in `computeCurve`.

import { useMemo, useState, type MouseEvent } from "react";
import { useApp } from "../app-context";
import { plural } from "../lib/format";
import { computeCurve } from "../lib/replay";

const W = 640;
const H = 280;
const M = { left: 46, right: 150, top: 40, bottom: 42 };
const PLOT_W = W - M.left - M.right;
const PLOT_H = H - M.top - M.bottom;

function ticks(max: number): number[] {
  const step = Math.max(1, Math.ceil(max / 6));
  const out: number[] = [];
  for (let v = 0; v <= max; v += step) out.push(v);
  if (out[out.length - 1] !== max) out.push(max);
  return out;
}

export function Curve() {
  const { view, goToStep } = useApp();
  const curve = useMemo(() => computeCurve(view.run), [view.run]);
  const [hoverX, setHoverX] = useState<number | null>(null);
  const { points } = curve;
  const end = points[points.length - 1]!;

  const maxX = Math.max(1, end.requests);
  const maxY = Math.max(1, ...points.map((p) => Math.max(p.found, p.accused)));
  const sx = (requests: number) => M.left + (requests / maxX) * PLOT_W;
  const sy = (count: number) => M.top + PLOT_H - (count / maxY) * PLOT_H;

  // Stairs: the value after k requests holds until the next request.
  const stairs = (pick: (p: (typeof points)[number]) => number) => {
    let d = `M ${sx(0)} ${sy(pick(points[0]!))}`;
    for (const point of points.slice(1)) d += ` H ${sx(point.requests)} V ${sy(pick(point))}`;
    if (end.requests === 0) d += ` H ${sx(maxX)}`;
    return d;
  };

  // Where the replay stands: the requests made up to the current step.
  const now = curve.requestSteps.filter((step) => step <= view.state.step).length;

  const foundLabelY = sy(end.found);
  const accusedLabelY = sy(end.accused);
  const collide = Math.abs(foundLabelY - accusedLabelY) < 15;
  const endX = sx(end.requests === 0 ? maxX : end.requests);

  const onMove = (event: MouseEvent<SVGRectElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width === 0) return;
    const ratio = (event.clientX - box.left) / box.width;
    setHoverX(Math.max(0, Math.min(end.requests, Math.round(ratio * maxX))));
  };
  const hovered = hoverX === null ? null : (points[hoverX] ?? null);

  return (
    <div>
      <div className="legend" aria-label="Legend">
        <span>
          <svg width="26" height="10" aria-hidden="true">
            <line x1="1" y1="5" x2="25" y2="5" style={{ stroke: "var(--series-1)", strokeWidth: 2 }} />
          </svg>
          persons meeting both thresholds (ready to accuse or accused)
        </span>
        <span>
          <svg width="26" height="10" aria-hidden="true">
            <line x1="1" y1="5" x2="25" y2="5" style={{ stroke: "var(--series-2)", strokeWidth: 2, strokeDasharray: "6 3" }} />
          </svg>
          persons accused
        </span>
      </div>
      <div className="viz">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          role="img"
          aria-label={`Persons found against document requests: ${end.found} found and ${end.accused} accused after ${plural(end.requests, "request")}.`}
        >
          {ticks(maxY).map((v) => (
            <g key={`y${v}`}>
              <line className="grid-line" x1={M.left} x2={M.left + PLOT_W} y1={sy(v)} y2={sy(v)} />
              <text className="num" x={M.left - 8} y={sy(v) + 4} textAnchor="end">
                {v}
              </text>
            </g>
          ))}
          {ticks(maxX).map((v) => (
            <text key={`x${v}`} className="num" x={sx(v)} y={M.top + PLOT_H + 16} textAnchor="middle">
              {v}
            </text>
          ))}
          <line className="axis-line" x1={M.left} x2={M.left + PLOT_W} y1={M.top + PLOT_H} y2={M.top + PLOT_H} />
          <text className="strong" x={M.left + PLOT_W / 2} y={H - 6} textAnchor="middle">
            Transaction IDs requested
          </text>
          <text className="strong" x={8} y={14}>
            Persons
          </text>

          {/* Position of the replay. */}
          <line className="threshold" x1={sx(now)} x2={sx(now)} y1={M.top - 6} y2={M.top + PLOT_H} />
          <text x={sx(now)} y={M.top - 11} textAnchor={sx(now) > M.left + PLOT_W / 2 ? "end" : "start"}>
            replay at step {view.state.step}: {now} requested
          </text>

          <path d={stairs((p) => p.found)} fill="none" stroke="var(--series-1)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          <path d={stairs((p) => p.accused)} fill="none" stroke="var(--series-2)" strokeWidth={2} strokeDasharray="6 3" strokeLinejoin="round" />
          <circle cx={endX} cy={sy(end.found)} r={4.5} fill="var(--series-1)" className="mark-ring" />
          <circle cx={endX} cy={sy(end.accused)} r={4.5} fill="var(--series-2)" className="mark-ring" />
          <text className="strong" x={endX + 10} y={foundLabelY + (collide ? -5 : 4)}>
            {end.found} meeting both
          </text>
          <text className="strong" x={endX + 10} y={accusedLabelY + (collide ? 13 : 4)}>
            {end.accused} accused
          </text>

          {hoverX !== null && <line className="axis-line" x1={sx(hoverX)} x2={sx(hoverX)} y1={M.top} y2={M.top + PLOT_H} />}
          <rect
            x={M.left}
            y={M.top}
            width={PLOT_W}
            height={PLOT_H}
            fill="transparent"
            style={{ cursor: "pointer" }}
            onMouseMove={onMove}
            onMouseLeave={() => setHoverX(null)}
            onClick={() => hovered && goToStep(hovered.step)}
          />
        </svg>
        {hoverX !== null && hovered && (
          <div
            className="tooltip"
            style={{
              left: `${(sx(hoverX) / W) * 100}%`,
              top: `${(M.top / H) * 100}%`,
              transform: sx(hoverX) > W * 0.55 ? "translate(calc(-100% - 12px), 4px)" : "translate(12px, 4px)",
            }}
          >
            <div className="t-title">After {plural(hoverX, "request")}</div>
            <dl>
              <dt>Meeting both thresholds</dt>
              <dd>{hovered.found}</dd>
              <dt>Accused</dt>
              <dd>{hovered.accused}</dd>
              <dt>Step of the request</dt>
              <dd>{hovered.step}</dd>
            </dl>
          </div>
        )}
      </div>
      <p className="small muted">
        A person counts from the request whose document the finding relies on (the latest requested document among the
        evidence behind it); a finding from free data alone counts from the number of requests made at that point.
        Baselines for random sampling and monetary unit sampling (ISA 530) are not part of the run file, so none is drawn.
        {curve.unmatchedRequests > 0 &&
          ` ${plural(curve.unmatchedRequests, "request_made event")} matched no "sent" line of the request ledger and count as one ID each.`}
        {curve.voidedRequests > 0 &&
          ` ${plural(curve.voidedRequests, "request_made event")} concern an ID that the ledger voided; they are not counted.`}
      </p>
      <details className="more" style={{ marginTop: 8 }}>
        <summary>Table of the curve</summary>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th className="r">IDs requested</th>
                <th className="r">Persons meeting both thresholds</th>
                <th className="r">Persons accused</th>
                <th className="r">Step of the request</th>
              </tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr key={point.requests} className="clickable" onClick={() => goToStep(point.step)}>
                  <td className="r">{point.requests}</td>
                  <td className="r">{point.found}</td>
                  <td className="r">{point.accused}</td>
                  <td className="r">{point.step}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
