// Small shared pieces: status badge, proof pips, source citation, ID chips, checks.

import { useState, type ReactNode } from "react";
import { useApp } from "../app-context";
import { SOURCE_TYPE_LABEL, STATUS_HINT, STATUS_LABEL, fmtPct, label, proofLabel } from "../lib/format";
import { ORIGINAL_LINK_TEXT, originalUrl } from "../lib/original";
import { firstStep } from "../lib/view";
import type { LinkStatus, Source } from "../types";

const STATUS_COLOR: Record<LinkStatus, string> = {
  candidate: "var(--st-neutral)",
  cleared: "var(--st-good)",
  ready_to_accuse: "var(--st-serious)",
  accused: "var(--st-critical)",
};

/**
 * One shape per status, so the status reads without colour: ring = candidate, square with a
 * check = cleared, triangle = ready to accuse, diamond = accused. Drawn around (0, 0).
 */
export function StatusShape({ status, r = 6 }: { status: LinkStatus; r?: number }) {
  const fill = STATUS_COLOR[status];
  switch (status) {
    case "candidate":
      return <circle r={r - 1.25} fill="var(--surface)" stroke={fill} strokeWidth={2.5} />;
    case "cleared":
      return (
        <g>
          <rect x={-r} y={-r} width={2 * r} height={2 * r} rx={1.5} fill={fill} />
          <path
            d={`M ${-r * 0.5} ${r * 0.05} L ${-r * 0.1} ${r * 0.45} L ${r * 0.55} ${-r * 0.4}`}
            fill="none"
            stroke="#ffffff"
            strokeWidth={Math.max(1.5, r * 0.3)}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </g>
      );
    case "ready_to_accuse":
      return <path d={`M 0 ${-r * 1.1} L ${r * 1.1} ${r * 0.85} L ${-r * 1.1} ${r * 0.85} Z`} fill={fill} />;
    case "accused":
      return <path d={`M 0 ${-r * 1.2} L ${r * 1.2} 0 L 0 ${r * 1.2} L ${-r * 1.2} 0 Z`} fill={fill} />;
  }
}

export function StatusGlyph({ status, size = 14 }: { status: LinkStatus; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="-8 -8 16 16" aria-hidden="true" focusable="false">
      <StatusShape status={status} r={6} />
    </svg>
  );
}

/**
 * The mark: a trail of three steps that ends at a document. Drawn in the current text colour, the
 * steps in the accent of the band it sits on.
 */
export function BrandMark({ size = 30 }: { size?: number }) {
  return (
    <svg className="brandmark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <circle className="trail" cx="3.4" cy="28.4" r="2.1" />
      <circle className="trail" cx="8" cy="24.3" r="2.1" />
      <circle className="trail" cx="12.6" cy="20.2" r="2.1" />
      <path
        d="M17.5 4h6.6L29 8.9v13.6a1.5 1.5 0 0 1-1.5 1.5h-10a1.5 1.5 0 0 1-1.5-1.5v-17A1.5 1.5 0 0 1 17.5 4z"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinejoin="round"
      />
      <path d="M24 4.3V9h4.7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
      <path d="M19.6 14h5.6M19.6 18.2h3.6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

export function StatusBadge({ status, title }: { status: LinkStatus; title?: string }) {
  return (
    <span className={`badge status-${status}`} title={title ?? STATUS_HINT[status]}>
      <StatusGlyph status={status} />
      {STATUS_LABEL[status]}
    </span>
  );
}

/** Proof level as a number and four pips; the pips are ink, not hue. */
export function ProofPips({ level, compact = false, words = false }: { level: number; compact?: boolean; words?: boolean }) {
  return (
    <span className="proof" title={`Proof level ${level} of 4: ${proofLabel(level)}`}>
      <span className="num">{compact ? `${level}/4` : `Proof ${level}/4`}</span>
      <span className="pips" aria-hidden="true">
        {[1, 2, 3, 4].map((i) => (
          <span key={i} className={i <= level ? "pip on" : "pip"} />
        ))}
      </span>
      {words && <span className="words">{proofLabel(level)}</span>}
    </span>
  );
}

export function Suspicion({ p }: { p: number | null }) {
  return <span className="num">{fmtPct(p)}</span>;
}

/** A check an auditor would do by hand, with its result in words. */
export function Check({ ok, children }: { ok: boolean | null; children: ReactNode }) {
  return (
    <span className={ok === false ? "check bad" : "check"}>
      <span className={ok === null ? "mark-na" : ok ? "mark-ok" : "mark-bad"} aria-hidden="true">
        {ok === null ? "?" : ok ? "✓" : "✗"}
      </span>
      <span>{children}</span>
    </span>
  );
}

export function NoCitation({ what }: { what?: string }) {
  return <span className="no-cite">{what ? `${what}: ` : ""}no citation in run file</span>;
}

export function Quote({ text }: { text: string }) {
  return text === "" ? <span className="quote empty">(empty quote in run file)</span> : <span className="quote">{text}</span>;
}

/**
 * The way from a citation to the record itself: the cockpit's view of the source with the passage
 * marked, in a new tab. Nothing is shown where no server is behind the page (the static preview).
 */
export function OriginalLink({ source, compact = false }: { source: Source; compact?: boolean }) {
  const url = originalUrl(source);
  if (url === null) return null;
  return (
    <a
      className={compact ? "original-link compact" : "original-link"}
      href={url}
      target="_blank"
      rel="noopener"
      onClick={(event) => event.stopPropagation()}
    >
      {ORIGINAL_LINK_TEXT} <span aria-hidden="true">↗</span>
    </a>
  );
}

/**
 * One citation: source type, file or document ID, locator unit and value, verbatim quote.
 * Clicking opens the source panel. With `original`, the link to the record itself stands under it.
 */
export function SourceCite({ source, original = false }: { source: Source | null; original?: boolean }) {
  const { openSource } = useApp();
  if (!source) return <NoCitation />;
  const cite = (
    <button
      type="button"
      className="cite"
      onClick={(event) => {
        event.stopPropagation();
        openSource(source);
      }}
      title="Open in the source panel"
    >
      <span className="where">
        <span className="tag">{label(SOURCE_TYPE_LABEL, source.source_type)}</span>
        <span className="id">{source.id}</span>
        <span className="nowrap">
          {source.locator.unit} <span className="mono">{source.locator.value}</span>
        </span>
        {source.transaction_id !== null && <span className="nowrap mono">{source.transaction_id}</span>}
        <span className="open" aria-hidden="true">
          source ›
        </span>
      </span>
      <Quote text={source.quote} />
    </button>
  );
  if (!original || originalUrl(source) === null) return cite;
  return (
    <div className="cite-with-original">
      {cite}
      <OriginalLink source={source} compact />
    </div>
  );
}

export function SourceList({ sources, original = false }: { sources: readonly Source[]; original?: boolean }) {
  if (sources.length === 0) return <NoCitation />;
  return (
    <div className="cites">
      {sources.map((source, i) => (
        <SourceCite key={i} source={source} original={original} />
      ))}
    </div>
  );
}

/**
 * A block that starts closed under its title. Its content is built only once it is opened, so a
 * long list costs nothing until somebody asks for it.
 */
export function Disclosure({ title, children }: { title: ReactNode; children: () => ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="disclosure">
      <h4 className="sub-title">
        <button type="button" className="disclosure-head" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className="marker" aria-hidden="true">
            {open ? "▾" : "▸"}
          </span>
          <span>{title}</span>
          <span className="disclosure-hint">{open ? "hide" : "show"}</span>
        </button>
      </h4>
      {open && <div className="disclosure-body">{children()}</div>}
    </div>
  );
}

/** A signal, evidence or transaction ID; opens it in the source panel. */
export function RefChip({ id }: { id: string }) {
  const { openRef } = useApp();
  return (
    <button
      type="button"
      className="chip"
      onClick={(event) => {
        event.stopPropagation();
        openRef(id);
      }}
      title={`Open ${id}`}
    >
      {id}
    </button>
  );
}

export function RefChips({ ids }: { ids: readonly (string | null)[] }) {
  const shown = ids.filter((id): id is string => id !== null);
  if (shown.length === 0) return <span className="muted small">none</span>;
  return (
    <span className="chips">
      {shown.map((id, i) => (
        <RefChip key={`${id}-${i}`} id={id} />
      ))}
    </span>
  );
}

export function PersonLink({ personId, caseId }: { personId: string; caseId?: string }) {
  const { view, openPerson } = useApp();
  const person = view.index.persons.get(personId);
  return (
    <button
      type="button"
      className="linkish"
      onClick={(event) => {
        event.stopPropagation();
        openPerson(personId, caseId);
      }}
      title="Open the case file"
    >
      {person ? person.name : `${personId} (not in run file)`}
    </button>
  );
}

/** "from step 9": jumps the replay to the step at which an item first appears. */
export function StepLink({ id }: { id: string }) {
  const { view, goToStep } = useApp();
  const step = firstStep(view, id);
  if (step === 0) return <span className="small muted">no step (not in the event log)</span>;
  return (
    <button type="button" className="linkish small" onClick={() => goToStep(step)} title={`Replay to step ${step}`}>
      from step {step}
    </button>
  );
}

/**
 * Shows a long list in portions: `shown` items now, and a line with a button for the next portion.
 * `what` names the items in the plural ("proposals").
 */
export function useShowMore(total: number, what: string, initial = 50, step = 200): { shown: number; more: ReactNode } {
  const [limit, setLimit] = useState(initial);
  const shown = Math.min(limit, total);
  const more =
    total > initial ? (
      <p className="small muted" style={{ margin: "8px 0 0" }}>
        {shown} of {total} {what} are listed.{" "}
        {shown < total ? (
          <button type="button" className="linkish" onClick={() => setLimit(limit + step)}>
            Show {Math.min(step, total - shown)} more
          </button>
        ) : (
          <button type="button" className="linkish" onClick={() => setLimit(initial)}>
            Show fewer
          </button>
        )}
      </p>
    ) : null;
  return { shown, more };
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Card({
  title,
  hint,
  actions,
  children,
  id,
}: {
  title?: ReactNode;
  hint?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  id?: string;
}) {
  return (
    <section className="card" id={id}>
      {(title || hint || actions) && (
        <div className="card-head">
          {title && <h3>{title}</h3>}
          {hint && <span className="hint">{hint}</span>}
          {actions && (
            <>
              <span className="spacer" />
              {actions}
            </>
          )}
        </div>
      )}
      {children}
    </section>
  );
}
