// Persons on two axes: suspicion (posterior probability from the run file) against proof level
// 0 to 4, with the two accusation thresholds drawn in. One mark per person-case link; the mark's
// shape is the status. The table next to the chart lists the same links.

import { useState, type KeyboardEvent } from "react";
import { useApp } from "../app-context";
import { PROOF_LEVELS, STATUS_LABEL, fmtPct, proofLabel } from "../lib/format";
import type { ReplayLink } from "../lib/replay";
import { compareLinks } from "../lib/view";
import type { LinkStatus } from "../types";
import { StatusGlyph, StatusShape } from "./bits";

const W = 760;
const H = 420;
const M = { left: 188, right: 30, top: 48, bottom: 46 };
const PLOT_W = W - M.left - M.right;
const PLOT_H = H - M.top - M.bottom;
const BAND = PLOT_H / 5;
const LABEL_ALL_UP_TO = 14;

const x = (p: number) => M.left + Math.max(0, Math.min(1, p)) * PLOT_W;
/** Top edge of the band of a proof level (level 4 is the top band). */
const bandTop = (level: number) => M.top + (4 - level) * BAND;

interface Point {
  link: ReplayLink;
  cx: number;
  cy: number;
  name: string;
  label: string;
}

/** Rough width of a 12px label; good enough to decide on which side of a mark it fits. */
const labelWidth = (text: string, strong: boolean) => text.length * (strong ? 7 : 6.4);

const STATUSES: LinkStatus[] = ["candidate", "ready_to_accuse", "accused", "cleared"];

export function Scatter() {
  const { view, openPerson, selectedPersonId } = useApp();
  const [active, setActive] = useState<string | null>(null);
  const { thresholds } = view.run;

  const plotted = view.links.filter((l) => l.posterior_probability !== null).sort(compareLinks);
  const unplotted = view.links.length - plotted.length;
  const casesPerPerson = new Map<string, number>();
  for (const link of plotted) casesPerPerson.set(link.person_id, (casesPerPerson.get(link.person_id) ?? 0) + 1);

  // Within a proof-level band, neighbours along x take different rows so labels do not sit on
  // top of each other. The vertical position inside a band carries no meaning.
  const points: Point[] = [];
  for (const { level } of PROOF_LEVELS) {
    const inBand = plotted
      .filter((l) => Math.max(0, Math.min(4, l.proof_level)) === level)
      .sort((a, b) => a.posterior_probability! - b.posterior_probability!);
    const rows = Math.min(inBand.length, 4);
    inBand.forEach((link, i) => {
      const row = rows <= 1 ? 0 : (i % rows) - (rows - 1) / 2;
      const name = view.index.persons.get(link.person_id)?.name ?? link.person_id;
      points.push({
        link,
        cx: x(link.posterior_probability!),
        cy: bandTop(level) + BAND / 2 + row * 15,
        name,
        label: (casesPerPerson.get(link.person_id) ?? 0) > 1 ? `${name} · ${link.case_id}` : name,
      });
    });
  }

  const minLevel = Math.max(0, Math.min(5, thresholds.accuse_min_proof_level));
  const zoneBottom = minLevel >= 5 ? M.top : bandTop(minLevel) + BAND;
  const zoneLeft = x(thresholds.accuse_min_probability);
  const labelAll = points.length <= LABEL_ALL_UP_TO;
  const key = (l: ReplayLink) => `${l.person_id}\u0000${l.case_id}`;
  const activePoint = points.find((p) => key(p.link) === active) ?? null;

  const onKey = (event: KeyboardEvent, point: Point) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openPerson(point.link.person_id, point.link.case_id);
    }
  };

  return (
    <div>
      <div className="legend" aria-label="Legend: status by shape">
        {STATUSES.map((status) => (
          <span key={status}>
            <StatusGlyph status={status} /> {STATUS_LABEL[status]}
          </span>
        ))}
        <span>
          <svg width="26" height="10" aria-hidden="true">
            <line x1="1" y1="5" x2="25" y2="5" className="threshold" style={{ stroke: "var(--ink)", strokeWidth: 1.25, strokeDasharray: "5 4" }} />
          </svg>
          accusation threshold
        </span>
      </div>
      <div className="viz">
        <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label="Persons by suspicion and proof level">
          {/* Zone in which both thresholds are met. */}
          {zoneBottom > M.top && zoneLeft < M.left + PLOT_W && (
            <rect className="zone" x={zoneLeft} y={M.top} width={M.left + PLOT_W - zoneLeft} height={zoneBottom - M.top} />
          )}
          <text x={M.left + PLOT_W} y={14} textAnchor="end" className="strong">
            Shaded: both thresholds met, the auditor decides
          </text>

          {/* Proof-level bands. */}
          {PROOF_LEVELS.map(({ level, short }) => (
            <g key={level}>
              <line className="grid-line" x1={M.left} x2={M.left + PLOT_W} y1={bandTop(level)} y2={bandTop(level)} />
              <text x={M.left - 12} y={bandTop(level) + BAND / 2 - 3} textAnchor="end" className="strong">
                Level {level}
              </text>
              <text x={M.left - 12} y={bandTop(level) + BAND / 2 + 12} textAnchor="end" style={{ fontSize: 11 }}>
                {short}
              </text>
            </g>
          ))}
          <line className="axis-line" x1={M.left} x2={M.left + PLOT_W} y1={M.top + PLOT_H} y2={M.top + PLOT_H} />
          <text x={12} y={14} className="strong">
            Proof level
          </text>

          {/* Suspicion axis. */}
          {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
            <g key={tick}>
              <line className="grid-line" x1={x(tick)} x2={x(tick)} y1={M.top} y2={M.top + PLOT_H} />
              <text x={x(tick)} y={M.top + PLOT_H + 16} textAnchor="middle" className="num">
                {tick * 100} %
              </text>
            </g>
          ))}
          <text x={M.left + PLOT_W / 2} y={H - 6} textAnchor="middle" className="strong">
            Suspicion (posterior probability)
          </text>

          {/* The two accusation thresholds. */}
          <line className="threshold" x1={zoneLeft} x2={zoneLeft} y1={M.top - 4} y2={M.top + PLOT_H} />
          <text
            x={zoneLeft}
            y={M.top - 9}
            textAnchor={zoneLeft > M.left + PLOT_W - 70 ? "end" : zoneLeft < M.left + 70 ? "start" : "middle"}
            className="strong"
          >
            threshold: suspicion ≥ {fmtPct(thresholds.accuse_min_probability)}
          </text>
          {minLevel >= 1 && minLevel <= 4 && (
            <>
              <line className="threshold" x1={M.left - 8} x2={M.left + PLOT_W} y1={zoneBottom} y2={zoneBottom} />
              <text x={M.left - 12} y={zoneBottom + 4} textAnchor="end" className="strong" style={{ fontSize: 11 }}>
                threshold: level ≥ {thresholds.accuse_min_proof_level}
              </text>
            </>
          )}

          {/* One mark per person-case link. */}
          {points.map((point) => {
            const k = key(point.link);
            const isActive = k === active;
            const selected = point.link.person_id === selectedPersonId;
            const emphasised = point.link.status === "ready_to_accuse" || point.link.status === "accused";
            const showLabel = labelAll || emphasised || isActive || selected;
            const strong = emphasised || selected;
            const width = labelWidth(point.label, strong);
            const labelLeft = point.cx + 13 + width > W - 4;
            // A label that runs across the suspicion threshold gets a plate, so the dashed line
            // does not strike through the name.
            const from = labelLeft ? point.cx - 13 - width : point.cx + 13;
            const crosses = from - 3 < zoneLeft && zoneLeft < from + width + 3;
            return (
              <g
                key={k}
                className="point"
                transform={`translate(${point.cx} ${point.cy})`}
                tabIndex={0}
                role="button"
                aria-label={`${point.label}: ${STATUS_LABEL[point.link.status]}, suspicion ${fmtPct(point.link.posterior_probability)}, proof level ${point.link.proof_level} of 4. Open the case file.`}
                onClick={() => openPerson(point.link.person_id, point.link.case_id)}
                onKeyDown={(event) => onKey(event, point)}
                onMouseEnter={() => setActive(k)}
                onMouseLeave={() => setActive((current) => (current === k ? null : current))}
                onFocus={() => setActive(k)}
                onBlur={() => setActive((current) => (current === k ? null : current))}
              >
                <circle className="hit" r={14} />
                <circle r={9.5} fill="var(--surface)" />
                <circle className="focus-ring" r={12} style={selected ? { stroke: "var(--ink)" } : undefined} />
                <StatusShape status={point.link.status} r={6} />
                {showLabel && crosses && (
                  <rect x={(labelLeft ? -13 - width : 13) - 4} y={-9} width={width + 8} height={18} rx={3} fill="var(--surface)" opacity={0.92} />
                )}
                {showLabel && (
                  <text className={strong ? "strong halo" : "halo"} x={labelLeft ? -13 : 13} y={4} textAnchor={labelLeft ? "end" : "start"}>
                    {point.label}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
        {activePoint && (
          <div
            className="tooltip"
            style={{
              left: `${(activePoint.cx / W) * 100}%`,
              top: `${(activePoint.cy / H) * 100}%`,
              transform: activePoint.cx > W * 0.6 ? "translate(calc(-100% - 16px), 14px)" : "translate(16px, 14px)",
            }}
          >
            <div className="t-title">{activePoint.name}</div>
            <div className="muted">
              {activePoint.link.case_id}: {view.index.cases.get(activePoint.link.case_id)?.title ?? "case not in run file"}
            </div>
            <dl>
              <dt>Status</dt>
              <dd>{STATUS_LABEL[activePoint.link.status]}</dd>
              <dt>Suspicion</dt>
              <dd>{fmtPct(activePoint.link.posterior_probability)}</dd>
              <dt>Proof level</dt>
              <dd>
                {activePoint.link.proof_level} of 4, {proofLabel(activePoint.link.proof_level)}
              </dd>
            </dl>
          </div>
        )}
      </div>
      {points.length === 0 && <p className="small muted">No person is linked to a case at this step of the replay.</p>}
      {unplotted > 0 && (
        <p className="small muted">
          {unplotted} link(s) have no known probability (no prior in the run file) and are listed in the table only.
        </p>
      )}
      {!labelAll && (
        <p className="small muted">
          With {points.length} marks, only persons that are ready to accuse or accused are labelled; the table lists all.
        </p>
      )}
    </div>
  );
}
