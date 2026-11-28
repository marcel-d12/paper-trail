// Display helpers. Nothing here creates a number: values are formatted as they stand in the run
// file, and the few derived figures (odds to probability, sum of terms) are plain arithmetic that
// the UI shows next to its inputs.

import type {
  CaseKind,
  CaseQueue,
  EventType,
  EvidenceKind,
  ExonerationResult,
  LinkStatus,
  RequestLedgerEntry,
  Source,
  SourceType,
  VerificationMethod,
} from "../types";

/** Proof levels as CLAUDE.md and the contract define them. */
export const PROOF_LEVELS: readonly { level: number; short: string; long: string }[] = [
  { level: 0, short: "anomaly only", long: "Anomaly only: a rule or reconciliation flagged it, nothing more." },
  { level: 1, short: "control breach documented", long: "A control breach is documented." },
  { level: 2, short: "document points at the user ID", long: "A document points at the user ID." },
  { level: 3, short: "innocent explanation refuted", long: "The innocent explanation is refuted by a document." },
  { level: 4, short: "two independent sources agree", long: "Two independent sources agree." },
];

export function proofLabel(level: number): string {
  return PROOF_LEVELS.find((p) => p.level === level)?.short ?? "unknown level";
}

export const STATUS_LABEL: Record<LinkStatus, string> = {
  candidate: "Candidate",
  cleared: "Cleared",
  ready_to_accuse: "Ready to accuse",
  accused: "Accused",
};

export const STATUS_HINT: Record<LinkStatus, string> = {
  candidate: "Flagged; at least one accusation threshold is not met.",
  cleared: "Checked and cleared; stays visible with the reason.",
  ready_to_accuse: "Both thresholds are met. The auditor decides whether to accuse.",
  accused: "An accusation was recorded in the event log.",
};

export const KIND_LABEL: Record<CaseKind, string> = {
  cash_out: "Cash out",
  profit_overstated: "Profit overstated",
  control_breach: "Control breach",
};

export const QUEUE_LABEL: Record<CaseQueue, string> = {
  fraud_candidate: "Fraud candidate",
  error_no_benefit: "Error without benefit",
  cleared: "Checked and cleared",
};

export const EXONERATION_LABEL: Record<ExonerationResult, string> = {
  pending: "Pending",
  not_testable: "Not testable",
  innocent_explanation_holds: "Innocent explanation holds",
  innocent_explanation_refuted: "Innocent explanation refuted",
};

export const VERIFICATION_LABEL: Record<VerificationMethod, string> = {
  copied_from_text: "Copied from text by code",
  matches_ledger: "Matches a ledger posting",
  second_independent_read: "Confirmed by a second independent read",
  unverified: "Unverified",
  unreadable: "Unreadable",
};

export const EVIDENCE_KIND_LABEL: Record<EvidenceKind, string> = {
  ledger_line: "Ledger line",
  free_document: "Free document",
  requested_document: "Requested document",
  reconciliation: "Reconciliation",
  absence_check: "Absence check",
};

export const SOURCE_TYPE_LABEL: Record<SourceType, string> = {
  free_file: "Free file",
  requested_document: "Requested document",
  ledger: "Ledger",
};

export const EVENT_LABEL: Record<EventType, string> = {
  signal_found: "Signal found",
  exoneration_tested: "Exoneration tested",
  request_proposed: "Request proposed",
  request_made: "Request made",
  document_read: "Document read",
  probability_changed: "Probability changed",
  proof_level_changed: "Proof level changed",
  person_cleared: "Person cleared",
  person_accused: "Person accused",
  auditor_decision: "Auditor decision",
};

export const LEDGER_EVENT_LABEL: Record<RequestLedgerEntry["event"], string> = {
  sent: "Sent",
  received: "Received",
  outcome: "Outcome",
  voided: "Voided",
  accusation_sent: "Accusation sent",
  accusation_answer: "Accusation answer",
};

/** Falls back to the raw value for enum members a newer contract might add. */
export function label<K extends string>(map: Record<K, string>, key: string): string {
  return (map as Record<string, string>)[key] ?? key;
}

/** `one_person_chain` -> `one person chain`. Rule and ratio names are identifiers from the engine. */
export function humanize(identifier: string): string {
  return identifier.replace(/_/g, " ");
}

function trimZeros(text: string): string {
  return text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
}

/** A probability as a percentage. More digits near 0 and 1 so that 0.0099 does not read as "1 %". */
export function fmtPct(p: number | null | undefined): string {
  if (p === null || p === undefined || !Number.isFinite(p)) return "unknown";
  const pct = p * 100;
  const digits = pct !== 0 && (Math.abs(pct) < 10 || Math.abs(pct) > 99) ? 2 : 1;
  return `${trimZeros(pct.toFixed(digits))} %`;
}

/** A plain number with at most `digits` decimals, no trailing zeros. */
export function fmtNum(n: number | null | undefined, digits = 4): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "unknown";
  return trimZeros(n.toFixed(digits));
}

const amountFormat = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function fmtAmount(n: number, currency?: string): string {
  const text = amountFormat.format(n);
  return currency ? `${text} ${currency}` : text;
}

/** `2026-01-01T10:03:00+0100` -> `2026-01-01 10:03`. Unparsed strings are shown as they are. */
export function fmtTs(ts: string): string {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::(\d{2}))?/.exec(ts);
  if (!m) return ts;
  const seconds = m[3] !== undefined && m[3] !== "00" ? `:${m[3]}` : "";
  return `${m[1]} ${m[2]}${seconds}`;
}

export function fmtTime(ts: string): string {
  const m = /^\d{4}-\d{2}-\d{2}T(\d{2}:\d{2})/.exec(ts);
  return m ? m[1]! : ts;
}

/** Identity of a cited location: the same file, document or ledger row at the same place. */
export function sourceKey(source: Source): string {
  return JSON.stringify([source.source_type, source.id, source.locator.unit, source.locator.value]);
}

/** `docs/audit_planning.txt, line 12` */
export function sourceWhere(source: Source): string {
  return `${source.id}, ${source.locator.unit} ${source.locator.value}`;
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** Local time with offset, in the same shape the engine writes (`2026-01-01T10:06:00+0100`). */
export function nowStamp(date = new Date()): string {
  const pad = (n: number) => String(Math.trunc(Math.abs(n))).padStart(2, "0");
  const offset = -date.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}` +
    `${sign}${pad(offset / 60)}${pad(offset % 60)}`
  );
}
