// Persons on two axes: suspicion (posterior probability from the run file) against proof level
// 0 to 4, with the two accusation thresholds drawn in. One mark per person-case link; links at the
// same position share a mark with a count. The mark's shape is the status. The table below the
// charts lists the same links.

import { useState, type KeyboardEvent } from "react";
import { useApp } from "../app-context";
import { PROOF_LEVELS, STATUS_LABEL, fmtPct, proofLabel } from "../lib/format";
import type { ReplayLink } from "../lib/replay";
import type { LinkStatus } from "../types";
import { StatusGlyph, StatusShape } from "./bits";

const W = 760;
const H = 420;
const M = { left: 188, right: 30, top: 48, bottom: 46 };
const PLOT_W = W - M.left - M.right;
const PLOT_H = H - M.top - M.bottom;
const BAND = PLOT_H / 5;
/** Up to this many links every mark is labelled; above it only those ready to accuse or accused. */
const LABEL_ALL_UP_TO = 14;
const ROWS = 4;

const x = (p: number) => M.left + Math.max(0, Math.min(1, p)) * PLOT_W;
/** Top edge of the band of a proof level (level 4 is the top band). */
const bandTop = (level: number) => M.top + (4 - level) * BAND;

/** The links that share one position; `links[0]` is the strongest and gives the mark its shape. */
interface Stack {
  key: string;
  cx: number;
  cy: number;
  links: ReplayLink[];
  label: string;
}

/** Rough width of a 12px label; good enough to decide on which side of a mark it fits. */
const labelWidth = (text: string, strong: boolean) => text.length * (strong ? 7 : 6.4);

const STATUSES: LinkStatus[] = ["candidate", "ready_to_accuse", "accused", "cleared"];

export function Scatter() {
  const { view, openPerson, selectedPersonId } = useApp();
  const [active, setActive] = useState<string | null>(null);
  const { thresholds } = view.run;

  // `view.links` is sorted strongest first, so each stack below starts with its strongest link.
  const plotted = view.links.filter((l) => l.posterior_probability !== null);
  const unplotted = view.links.length - plotted.length;
  const casesPerPerson = new Map<string, number>();
  for (const link of plotted) casesPerPerson.set(link.person_id, (casesPerPerson.get(link.person_id) ?? 0) + 1);
  const nameOf = (link: ReplayLink) => view.index.persons.get(link.person_id)?.name ?? link.person_id;

  // Within a proof-level band, links at the same suspicion (to the pixel) form one stack, and
  // neighbouring stacks take different rows so that marks and labels do not sit on top of each
  // other. The vertical position inside a band carries no meaning.
  const stacks: Stack[] = [];
  for (const { level } of PROOF_LEVELS) {
    const byX = new Map<number, ReplayLink[]>();
    for (const link of plotted) {
      if (Math.max(0, Math.min(4, link.proof_level)) !== level) continue;
      const cx = Math.round(x(link.posterior_probability!));
      const list = byX.get(cx);
      if (list) list.push(link);
      else byX.set(cx, [link]);
    }
    const columns = [...byX.entries()].sort((a, b) => a[0] - b[0]);
    const rows = Math.min(columns.length, ROWS);
    columns.forEach(([cx, links], i) => {
      const row = rows <= 1 ? 0 : (i % rows) - (rows - 1) / 2;
      // One label names every person of the stack (up to three), so that two persons at the same
      // position are both readable; a person with several cases here is named once with the count.
      const inStack = new Map<string, ReplayLink[]>();
      for (const link of links) inStack.set(link.person_id, [...(inStack.get(link.person_id) ?? []), link]);
      const named = [...inStack.values()].map((mine) => {
        const first = mine[0]!;
        const name = nameOf(first);
        if (mine.length > 1) return `${name} (${mine.length} cases)`;
        return (casesPerPerson.get(first.person_id) ?? 0) > 1 ? `${name} · ${first.case_id}` : name;
      });
      stacks.push({
        key: `${level}:${cx}`,
        cx,
        cy: bandTop(level) + BAND / 2 + row * 15,
        links,
        label: named.slice(0, 3).join(", ") + (named.length > 3 ? ` + ${named.length - 3} more persons` : ""),
      });
    });
  }

  const minLevel = Math.max(0, Math.min(5, thresholds.accuse_min_proof_level));
  const zoneBottom = minLevel >= 5 ? M.top : bandTop(minLevel) + BAND;
  const zoneLeft = x(thresholds.accuse_min_probability);
  const labelAll = plotted.length <= LABEL_ALL_UP_TO;
  const activeStack = stacks.find((s) => s.key === active) ?? null;

  const emphasised = (s: Stack) => s.links[0]!.status === "ready_to_accuse" || s.links[0]!.status === "accused";
  const selected = (s: Stack) => selectedPersonId !== null && s.links.some((l) => l.person_id === selectedPersonId);

  // Decide which stacks carry a label: the one under the pointer first, then selected and
  // emphasised ones, then (if there are few) the rest. A label that would cover one already placed
  // is left out; the tooltip and the table still name the person.
  const labels = new Map<string, { left: boolean; width: number; strong: boolean; plate: boolean }>();
  const placed: { x0: number; x1: number; y: number }[] = [];
  const wantsLabel = (s: Stack) => labelAll || emphasised(s) || selected(s) || s.key === active;
  const priority = (s: Stack) => (s.key === active ? 0 : selected(s) ? 1 : emphasised(s) ? 2 : 3);
  let hiddenLabels = 0;
  for (const stack of stacks.filter(wantsLabel).sort((a, b) => priority(a) - priority(b))) {
    const strong = emphasised(stack) || selected(stack);
    const width = labelWidth(stack.label, strong);
    const left = stack.cx + 13 + width > W - 4;
    const x0 = left ? stack.cx - 13 - width : stack.cx + 13;
    const x1 = x0 + width;
    const coversLabel = placed.some((p) => Math.abs(p.y - stack.cy) < 13 && x0 < p.x1 + 4 && p.x0 < x1 + 4);
    // A label of a mark that is not emphasised also gives way to other marks.
    const coversMark =
      !strong && stack.key !== active && stacks.some((other) => other !== stack && Math.abs(other.cy - stack.cy) < 12 && x0 < other.cx + 9 && other.cx - 9 < x1);
    if (coversLabel || coversMark) {
      hiddenLabels += 1;
      continue;
    }
    placed.push({ x0, x1, y: stack.cy });
    // A label that runs across the suspicion threshold gets a plate, so the dashed line does not
    // strike through the name.
    labels.set(stack.key, { left, width, strong, plate: x0 - 3 < zoneLeft && zoneLeft < x1 + 3 });
  }

  const open = (stack: Stack) => openPerson(stack.links[0]!.person_id, stack.links[0]!.case_id);
  const onKey = (event: KeyboardEvent, stack: Stack) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      open(stack);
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
            <line x1="1" y1="5" x2="25" y2="5" style={{ stroke: "var(--ink)", strokeWidth: 1.25, strokeDasharray: "5 4" }} />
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

          {/* One mark per position; unlabelled stacks show how many links they hold. */}
          {stacks.map((stack) => {
            const top = stack.links[0]!;
            const label = labels.get(stack.key);
            const n = stack.links.length;
            return (
              <g
                key={stack.key}
                className="point"
                transform={`translate(${stack.cx} ${stack.cy})`}
                tabIndex={0}
                role="button"
                aria-label={`${stack.label}: ${STATUS_LABEL[top.status]}, suspicion ${fmtPct(top.posterior_probability)}, proof level ${top.proof_level} of 4. Open the case file.`}
                onClick={() => open(stack)}
                onKeyDown={(event) => onKey(event, stack)}
                onMouseEnter={() => setActive(stack.key)}
                onMouseLeave={() => setActive((current) => (current === stack.key ? null : current))}
                onFocus={() => setActive(stack.key)}
                onBlur={() => setActive((current) => (current === stack.key ? null : current))}
              >
                <circle className="hit" r={14} />
                <circle r={9.5} fill="var(--surface)" />
                <circle className="focus-ring" r={12} style={selected(stack) ? { stroke: "var(--ink)" } : undefined} />
                <StatusShape status={top.status} r={6} />
                {label && label.plate && (
                  <rect x={(label.left ? -13 - label.width : 13) - 4} y={-9} width={label.width + 8} height={18} rx={3} fill="var(--surface)" opacity={0.92} />
                )}
                {label ? (
                  <text className={label.strong ? "strong halo" : "halo"} x={label.left ? -13 : 13} y={4} textAnchor={label.left ? "end" : "start"}>
                    {stack.label}
                  </text>
                ) : (
                  n > 1 && (
                    <text className="halo num" x={9} y={-7} style={{ fontSize: 10 }}>
                      ×{n}
                    </text>
                  )
                )}
              </g>
            );
          })}
        </svg>
        {activeStack && (
          <div
            className="tooltip"
            style={{
              left: `${(activeStack.cx / W) * 100}%`,
              top: `${(activeStack.cy / H) * 100}%`,
              transform: activeStack.cx > W * 0.6 ? "translate(calc(-100% - 16px), 14px)" : "translate(16px, 14px)",
            }}
          >
            <div className="t-title">{nameOf(activeStack.links[0]!)}</div>
            <div className="muted">
              {activeStack.links[0]!.case_id}: {view.index.cases.get(activeStack.links[0]!.case_id)?.title ?? "case not in run file"}
            </div>
            <dl>
              <dt>Status</dt>
              <dd>{STATUS_LABEL[activeStack.links[0]!.status]}</dd>
              <dt>Suspicion</dt>
              <dd>{fmtPct(activeStack.links[0]!.posterior_probability)}</dd>
              <dt>Proof level</dt>
              <dd>
                {activeStack.links[0]!.proof_level} of 4, {proofLabel(activeStack.links[0]!.proof_level)}
              </dd>
            </dl>
            {activeStack.links.length > 1 && (
              <div className="muted" style={{ marginTop: 4 }}>
                {activeStack.links.length} links at this position, also:{" "}
                {activeStack.links
                  .slice(1, 5)
                  .map((l) => `${nameOf(l)} (${l.case_id})`)
                  .join(", ")}
                {activeStack.links.length > 5 && ` and ${activeStack.links.length - 5} more`}. The table lists all.
              </div>
            )}
          </div>
        )}
      </div>
      {stacks.length === 0 && <p className="small muted">No person is linked to a case at this step of the replay.</p>}
      {unplotted > 0 && (
        <p className="small muted">
          {unplotted} link(s) have no known probability (no prior in the run file) and are listed in the table only.
        </p>
      )}
      {(!labelAll || hiddenLabels > 0) && (
        <p className="small muted">
          {plotted.length} links on {stacks.length} marks.
          {!labelAll && " Only persons that are ready to accuse or accused are labelled."}
          {hiddenLabels > 0 && ` ${hiddenLabels} label(s) are left out where they would cover another.`} A count next to a mark
          says how many links share the position; the table lists all.
        </p>
      )}
    </div>
  );
}
