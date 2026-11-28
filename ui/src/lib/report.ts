// Report export: one self-contained file (HTML or Markdown) listing each person, status,
// calculation and cited sources. Built as a list of blocks first, so both formats say the same.
// All text from the run file is untrusted (it comes out of documents) and is escaped on rendering.

import type { Source } from "../types";
import { amountCheck, materialityCheck, suspicionCalc } from "./calc";
import { evidenceDecision, linkDecision, type EffectiveDecision, type SessionDecisions } from "./decisions";
import {
  EVIDENCE_KIND_LABEL,
  EXONERATION_LABEL,
  KIND_LABEL,
  LEDGER_EVENT_LABEL,
  QUEUE_LABEL,
  SOURCE_TYPE_LABEL,
  STATUS_LABEL,
  VERIFICATION_LABEL,
  fmtAmount,
  fmtNum,
  fmtPct,
  fmtTs,
  humanize,
  label,
  proofLabel,
} from "./format";
import { personOfUser } from "./model";
import type { ReplayLink } from "./replay";
import {
  caseVisible,
  evidenceOfCase,
  linksOfCase,
  personsWithLinks,
  requestBudget,
  signalsOfCase,
  type View,
} from "./view";
import type { RequestLedgerEntry } from "../types";

export type Block =
  | { t: "h"; level: 1 | 2 | 3 | 4; text: string }
  | { t: "p"; text: string }
  | { t: "note"; text: string }
  | { t: "kv"; rows: [string, string][] }
  | { t: "table"; head: string[]; rows: string[][] }
  | { t: "list"; items: string[] }
  | { t: "cite"; label: string; source: Source | null };

export const NO_CITATION = "no citation in run file";

function decisionText(decision: EffectiveDecision | null): string {
  if (!decision) return "open (no decision)";
  const origin = decision.origin === "session" ? "this session" : "run file";
  const note = decision.note ? `; note: ${decision.note}` : "";
  return `${decision.verdict} by ${decision.by}, ${fmtTs(decision.ts)} (${origin})${note}`;
}

export function ledgerDetails(entry: RequestLedgerEntry): string {
  switch (entry.event) {
    case "sent":
      return `Reason: ${entry.reason}. Expected before: ${entry.expected ?? "not stated"}.`;
    case "received":
      return entry.empty ? "Response was empty." : "Document received.";
    case "outcome":
      return `Outcome after: ${entry.outcome}`;
    case "voided":
      return `Reason: ${entry.reason}. Leaderboard count ${entry.leaderboard_count} for ${entry.counted_cases.join(", ")}.`;
    case "accusation_sent":
      return `${entry.name}, employee number ${entry.employee_id}. Transactions: ${entry.transaction_ids.join(", ") || "none"}. Documents: ${entry.document_ids.join(", ") || "none"}. Reasoning: ${entry.reasoning}`;
    case "accusation_answer":
      return `Employee number ${entry.employee_id}. Answer: ${JSON.stringify(entry.answer)}`;
  }
}

function linkBlocks(view: View, link: ReplayLink, session: SessionDecisions, out: Block[]): void {
  const { index, run } = view;
  const c = index.cases.get(link.case_id);
  out.push({ t: "h", level: 4, text: `Case ${link.case_id}: ${c ? c.title : "not in run file"}` });
  const calc = suspicionCalc(link);
  out.push({
    t: "kv",
    rows: [
      ["Status", `${STATUS_LABEL[link.status]}${link.in_event_log ? "" : " (taken from person_case_links; not in the event log)"}`],
      ["Kind of case", c ? label(KIND_LABEL, c.kind) : "unknown"],
      ["Queue", c ? label(QUEUE_LABEL, c.queue) : "unknown"],
      ["User ID", link.user_id ?? "unknown"],
      ["Suspicion (engine)", fmtPct(link.posterior_probability)],
      ["Proof level", `${link.proof_level} of 4: ${proofLabel(link.proof_level)}`],
      ["Evidence cited for the proof level", link.proof_evidence_ids.join(", ") || "none"],
      ...(link.cleared_reason
        ? ([["Cleared because", `${link.cleared_reason}${link.cleared_refs.length > 0 ? ` (based on ${link.cleared_refs.join(", ")})` : ""}`]] as [string, string][])
        : []),
      ["Auditor's conclusion", decisionText(linkDecision(session, link))],
    ],
  });
  if (c) out.push({ t: "p", text: `Engine summary (${NO_CITATION} for the summary itself; see signals and evidence): ${c.summary}` });
  if (link.proof_steps.length > 0) {
    out.push({
      t: "table",
      head: ["Proof level reached", "Because", "Evidence", "Signals"],
      rows: link.proof_steps.map((step) => [String(step.level), step.statement, step.evidence_ids.join(", ") || "none", step.signal_ids.join(", ") || "none"]),
    });
  }
  if (link.proof_note !== null) out.push({ t: "p", text: `Engine's remark on the proof level: ${link.proof_note}` });

  out.push({ t: "p", text: `Suspicion, open calculation. Odds: ${calc.expression}.` });
  out.push({
    t: "table",
    head: ["Factor", "Ratio", "Odds after", "Probability after", "Engine log", "Basis"],
    rows: [
      ["Prior odds", fmtNum(calc.prior_odds, 6), fmtNum(calc.prior_odds, 6), fmtPct(calc.prior_probability), "", "prior"],
      ...calc.rows.map((row) => [
        humanize(row.ratio.name),
        row.ratio.ratio === null ? "not in run file" : `× ${fmtNum(row.ratio.ratio, 6)}`,
        fmtNum(row.odds, 6),
        fmtPct(row.probability),
        row.ratio.seq === null ? "no event" : `${fmtPct(row.ratio.from)} to ${fmtPct(row.ratio.to)} (seq ${row.ratio.seq})`,
        [row.ratio.signal_id, row.ratio.evidence_id].filter((x) => x !== null).join(", ") || "none named",
      ]),
    ],
  });
  out.push({
    t: "p",
    text:
      calc.matches === null
        ? `Engine posterior ${fmtPct(calc.engine_probability)}; it cannot be recomputed from the factors in the run file.`
        : `Recomputed ${fmtNum(calc.product_odds, 6)} / (1 + ${fmtNum(calc.product_odds, 6)}) = ${fmtPct(calc.recomputed_probability)}; engine posterior ${fmtPct(calc.engine_probability)}: ${calc.matches ? "agrees" : "DOES NOT AGREE"}.`,
  });

  if (c?.amount) {
    const a = c.amount;
    const check = amountCheck(a);
    out.push({ t: "p", text: `Amount, as a formula over cited ledger lines: ${a.expression}.` });
    out.push({
      t: "table",
      head: ["Sign", "Ledger line", "Amount", "Source"],
      rows: a.terms.map((term) => [term.sign === 1 ? "+" : "−", term.label, fmtAmount(term.amount, a.currency), `${term.source.id}, ${term.source.locator.unit} ${term.source.locator.value}`]),
    });
    a.terms.forEach((term) => out.push({ t: "cite", label: `Ledger line "${term.label}"`, source: term.source }));
    const m = materialityCheck(a, c.materiality_ratio, run.materiality);
    out.push({
      t: "kv",
      rows: [
        ["Sum of the cited lines", `${fmtAmount(check.sum_of_terms, a.currency)} (${check.net_matches_terms ? "equals net" : "DOES NOT EQUAL net"})`],
        ["Net", fmtAmount(a.net, a.currency)],
        ["VAT", fmtAmount(a.vat, a.currency)],
        ["Gross", `${fmtAmount(a.gross, a.currency)} (${check.gross_matches ? "net + VAT = gross" : "net + VAT DOES NOT EQUAL gross"})`],
        [
          "Net against overall materiality",
          c.materiality_ratio === null ? "not stated in run file" : `${fmtNum(c.materiality_ratio, 4)} (run file)${m.recomputed_ratio === null ? "" : `; recomputed ${fmtNum(m.recomputed_ratio, 4)}`}`,
        ],
      ],
    });
  } else {
    out.push({ t: "p", text: "Amount: none in the run file for this case." });
  }

  const signals = signalsOfCase(view, link.case_id);
  for (const s of signals) {
    out.push({ t: "p", text: `Signal ${s.signal_id} (rule ${humanize(s.rule)}; user IDs ${s.user_ids.join(", ") || "none"}): ${s.statement}` });
    if (s.sources.length === 0) out.push({ t: "cite", label: `Signal ${s.signal_id}`, source: null });
    s.sources.forEach((source) => out.push({ t: "cite", label: `Signal ${s.signal_id}`, source }));
    const test = s.exoneration_test;
    out.push({ t: "p", text: `Exoneration test "${humanize(test.name)}": ${label(EXONERATION_LABEL, test.result)}. ${test.reason}` });
    if (test.sources.length === 0) out.push({ t: "cite", label: `Exoneration test of ${s.signal_id}`, source: null });
    test.sources.forEach((source) => out.push({ t: "cite", label: `Exoneration test of ${s.signal_id}`, source }));
  }
  for (const e of evidenceOfCase(view, link.case_id)) {
    const pointsTo =
      e.points_to_user_id === null
        ? "points to no user ID"
        : `points to ${e.points_to_user_id}${e.points_to_user_id === link.user_id ? " (this person's user ID)" : ` (${personOfUser(index, e.points_to_user_id)?.name ?? "no person mapped"}; does not count for this person)`}`;
    out.push({
      t: "p",
      text:
        `Evidence ${e.evidence_id} (${label(EVIDENCE_KIND_LABEL, e.kind)}): ${e.statement} It ${pointsTo}. ` +
        `Verification: ${label(VERIFICATION_LABEL, e.verification.method)}; ${e.verification.usable ? "usable" : "NOT usable as proof"}. ` +
        `${link.proof_evidence_ids.includes(e.evidence_id) ? "Cited for the proof level. " : ""}` +
        `Auditor: ${decisionText(evidenceDecision(session, view.state, e.evidence_id))}.`,
    });
    out.push({ t: "cite", label: `Evidence ${e.evidence_id}`, source: e.source });
  }
}

export function buildReport(view: View, session: SessionDecisions, exportedAt: string): Block[] {
  const { run, index, state } = view;
  const out: Block[] = [];
  out.push({ t: "h", level: 1, text: "Paper Trail: investigation report" });
  out.push({
    t: "p",
    text:
      "AI supports. Auditors decide. This report lists what the engine found and what the auditor decided. " +
      "Every figure is taken from the run file; a probability is prior odds times the named likelihood ratios; " +
      "each statement cites its source with a verbatim quote.",
  });
  out.push({
    t: "kv",
    rows: [
      ["Dataset", `${run.dataset.name}${run.dataset.synthetic ? " (synthetic data)" : ""}`],
      ["Run generated", fmtTs(run.dataset.generated_at)],
      ["Report exported", fmtTs(exportedAt)],
      ["Contract version", run.contract_version],
      ["State shown", `after step ${state.step} of ${state.total}${view.isFinal ? " (final state)" : " (replay, not the final state)"}`],
      [
        "Event log against person_case_links",
        view.finalDiffs.length === 0 ? "the full replay reproduces the final state" : `${view.finalDiffs.length} difference(s), listed under data checks`,
      ],
    ],
  });

  out.push({ t: "h", level: 2, text: "Thresholds and materiality" });
  out.push({
    t: "p",
    text: `A person is ready to accuse only if suspicion is at least ${fmtPct(run.thresholds.accuse_min_probability)} and the proof level is at least ${run.thresholds.accuse_min_proof_level} (${proofLabel(run.thresholds.accuse_min_proof_level)}). Whether to accuse is the auditor's decision.`,
  });
  if (run.materiality) {
    const m = run.materiality;
    out.push({
      t: "kv",
      rows: [
        ["Overall materiality", fmtAmount(m.overall, m.currency)],
        ["Performance materiality", m.performance === null ? "not stated" : fmtAmount(m.performance, m.currency)],
        ["Clearly trivial", m.trivial === null ? "not stated" : fmtAmount(m.trivial, m.currency)],
      ],
    });
    out.push({ t: "cite", label: "Materiality", source: m.source });
  } else {
    out.push({ t: "p", text: "The run file states no materiality." });
  }

  const rows = personsWithLinks(view);
  out.push({ t: "h", level: 2, text: "Summary" });
  if (rows.length === 0) out.push({ t: "p", text: "No person is linked to a case at this step." });
  else {
    out.push({
      t: "table",
      head: ["Person", "Employee number", "User ID", "Case", "Status", "Suspicion", "Proof level", "Net amount", "Auditor's conclusion"],
      rows: rows.flatMap((row) =>
        row.links.map((link) => {
          const c = index.cases.get(link.case_id);
          const decision = linkDecision(session, link);
          return [
            row.person?.name ?? `${row.person_id} (not in run file)`,
            row.person?.employee_number ?? "unknown",
            link.user_id ?? "unknown",
            `${link.case_id}${c ? `: ${c.title}` : ""}`,
            STATUS_LABEL[link.status],
            fmtPct(link.posterior_probability),
            `${link.proof_level} of 4`,
            c?.amount ? fmtAmount(c.amount.net, c.amount.currency) : "none",
            decision ? decision.verdict : "open",
          ];
        }),
      ),
    });
  }

  const budget = requestBudget(view);
  out.push({ t: "h", level: 2, text: "Document requests" });
  out.push({
    t: "kv",
    rows: [
      ["Cap", String(budget.cap)],
      ["Counted transaction IDs", `${budget.counted.length} (${budget.sent} sent, ${budget.voided} voided)`],
      ["Left under the cap", `${budget.cap} − ${budget.counted.length} = ${budget.remaining}`],
      ["Accusations sent", String(budget.accusations)],
    ],
  });

  out.push({ t: "h", level: 2, text: "Persons" });
  for (const row of rows) {
    const p = row.person;
    out.push({ t: "h", level: 3, text: p ? `${p.name} (${p.employee_number})` : `${row.person_id} (not in run file)` });
    if (p) {
      out.push({ t: "kv", rows: [["Person ID", p.person_id], ["Role", p.role ?? "not stated"], ["Department", p.department ?? "not stated"]] });
      out.push({ t: "cite", label: "Staff record", source: p.source });
    }
    for (const user of index.usersByPerson.get(row.person_id) ?? []) {
      out.push({
        t: "p",
        text: `User ID ${user.user_id} is mapped to this person. What would prove who sat at the keyboard: ${user.keyboard_proof_needed ?? "not stated in run file"}.`,
      });
      out.push({ t: "cite", label: `Mapping of ${user.user_id}`, source: user.mapping_source });
    }
    for (const link of row.links) linkBlocks(view, link, session, out);
  }

  out.push({ t: "h", level: 2, text: "Checked and cleared" });
  const cleared = view.links.filter((l) => l.status === "cleared");
  if (cleared.length === 0) out.push({ t: "p", text: "Nothing has been cleared at this step." });
  else {
    out.push({
      t: "table",
      head: ["Person", "Case", "Reason"],
      rows: cleared.map((l) => [
        index.persons.get(l.person_id)?.name ?? l.person_id,
        `${l.case_id}: ${index.cases.get(l.case_id)?.title ?? "not in run file"}`,
        l.cleared_reason ?? "no reason in run file",
      ]),
    });
  }

  out.push({ t: "h", level: 2, text: "Errors without benefit (ISA 240: error, not fraud)" });
  const errors = run.cases.filter((c) => c.queue === "error_no_benefit" && caseVisible(view, c));
  if (errors.length === 0) out.push({ t: "p", text: "No case is in the error queue at this step." });
  else {
    out.push({
      t: "table",
      head: ["Case", "Summary", "Persons", "Net amount"],
      rows: errors.map((c) => [
        `${c.case_id}: ${c.title}`,
        c.summary,
        linksOfCase(view, c.case_id).map((l) => index.persons.get(l.person_id)?.name ?? l.person_id).join(", ") || "none",
        c.amount ? fmtAmount(c.amount.net, c.amount.currency) : "none",
      ]),
    });
  }

  out.push({ t: "h", level: 2, text: "Request ledger" });
  if (state.ledger.length === 0) out.push({ t: "p", text: "No request has been made at this step." });
  else {
    out.push({
      t: "table",
      head: ["Time", "Case", "Event", "Transaction ID", "Details"],
      rows: state.ledger.map(({ entry }) => [
        fmtTs(entry.ts),
        entry.case,
        label(LEDGER_EVENT_LABEL, entry.event),
        "transaction_id" in entry ? entry.transaction_id : "",
        ledgerDetails(entry),
      ]),
    });
  }

  const checks = [...view.finalDiffs, ...state.warnings, ...index.referenceProblems];
  out.push({ t: "h", level: 2, text: "Data checks" });
  if (checks.length === 0) out.push({ t: "p", text: "The event log reproduces the final state and every reference in the run file resolves." });
  else out.push({ t: "list", items: checks });
  return out;
}

// ---------------------------------------------------------------------------------------------
// Markdown

/** Escapes Markdown syntax in running text. Underscores inside identifiers are left alone. */
export function mdEscape(text: string): string {
  return text
    .replace(/\r?\n/g, " ")
    .replace(/([\\`*[\]<>|#])/g, "\\$1")
    .replace(/(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])/g, "\\_");
}

/** A verbatim one-line quote as a code span; the fence is longer than any backtick run inside. */
export function mdCode(text: string): string {
  const longest = Math.max(0, ...(text.match(/`+/g) ?? []).map((run) => run.length));
  const fence = "`".repeat(longest + 1);
  const pad = text.startsWith("`") || text.endsWith("`") || text.trim() !== text ? " " : "";
  return `${fence}${pad}${text}${pad}${fence}`;
}

/** The lines of a quote block inside a blockquote: a code span, or a fenced block if the quote has line breaks. */
export function mdQuoteLines(quote: string): string[] {
  if (quote === "") return ["> Quote: (empty quote in run file)"];
  if (!/[\r\n]/.test(quote)) return [`> Quote: ${mdCode(quote)}`];
  const longest = Math.max(2, ...(quote.match(/`+/g) ?? []).map((run) => run.length));
  const fence = "`".repeat(longest + 1);
  return ["> Quote:", `> ${fence}`, ...quote.split(/\r?\n/).map((line) => `> ${line}`), `> ${fence}`];
}

function citeWhere(source: Source): string {
  const tx = source.transaction_id ? `, transaction ${source.transaction_id}` : "";
  return `${label(SOURCE_TYPE_LABEL, source.source_type)} ${source.id}, ${source.locator.unit} ${source.locator.value}${tx}`;
}

export function toMarkdown(blocks: Block[]): string {
  const lines: string[] = [];
  for (const block of blocks) {
    switch (block.t) {
      case "h":
        lines.push(`${"#".repeat(block.level)} ${mdEscape(block.text)}`, "");
        break;
      case "p":
        lines.push(mdEscape(block.text), "");
        break;
      case "note":
        lines.push(`**Note:** ${mdEscape(block.text)}`, "");
        break;
      case "kv":
        for (const [key, value] of block.rows) lines.push(`- **${mdEscape(key)}:** ${mdEscape(value)}`);
        lines.push("");
        break;
      case "list":
        for (const item of block.items) lines.push(`- ${mdEscape(item)}`);
        lines.push("");
        break;
      case "table":
        lines.push(`| ${block.head.map(mdEscape).join(" | ")} |`);
        lines.push(`| ${block.head.map(() => "---").join(" | ")} |`);
        for (const row of block.rows) lines.push(`| ${row.map(mdEscape).join(" | ")} |`);
        lines.push("");
        break;
      case "cite":
        if (block.source === null) {
          lines.push(`> Source for ${mdEscape(block.label)}: ${NO_CITATION}.`, "");
        } else {
          lines.push(`> Source for ${mdEscape(block.label)}: ${mdEscape(citeWhere(block.source))}`);
          lines.push(...mdQuoteLines(block.source.quote), "");
        }
        break;
    }
  }
  return `${lines.join("\n").trimEnd()}\n`;
}

// ---------------------------------------------------------------------------------------------
// HTML

export function htmlEscape(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

const REPORT_CSS = `
:root { color-scheme: light dark; --ink: #191919; --ink2: #5d5c58; --line: #d9d7d0; --bg: #ffffff; --soft: #f5f4f0; }
@media (prefers-color-scheme: dark) { :root { --ink: #efefef; --ink2: #a3a29d; --line: #3a3a38; --bg: #191919; --soft: #232322; } }
@media print { :root { --ink: #000; --ink2: #333; --line: #999; --bg: #fff; --soft: #f2f2f2; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 14px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 1000px; margin: 0 auto; padding: 32px 24px 64px; }
h1 { font-size: 26px; margin: 0 0 8px; } h2 { font-size: 19px; margin: 36px 0 8px; padding-top: 12px; border-top: 2px solid var(--ink); }
h3 { font-size: 16px; margin: 28px 0 6px; } h4 { font-size: 14px; margin: 22px 0 6px; text-transform: none; }
p { margin: 6px 0; max-width: 85ch; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: 2px 16px; margin: 8px 0; }
dt { color: var(--ink2); } dd { margin: 0; }
.table-wrap { overflow-x: auto; margin: 8px 0; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { text-align: left; vertical-align: top; padding: 4px 10px 4px 0; border-bottom: 1px solid var(--line); }
th { color: var(--ink2); font-weight: 600; font-size: 12px; }
.cite { margin: 6px 0 10px; padding: 6px 10px; border-left: 3px solid var(--ink2); background: var(--soft); }
.cite .where { color: var(--ink2); font-size: 12.5px; }
.cite blockquote { margin: 2px 0 0; font: 13px/1.45 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
.note { border: 1px solid var(--line); padding: 6px 10px; }
ul { margin: 6px 0; padding-left: 20px; }
`;

export function toHtml(blocks: Block[], title: string): string {
  const body: string[] = [];
  for (const block of blocks) {
    switch (block.t) {
      case "h":
        body.push(`<h${block.level}>${htmlEscape(block.text)}</h${block.level}>`);
        break;
      case "p":
        body.push(`<p>${htmlEscape(block.text)}</p>`);
        break;
      case "note":
        body.push(`<p class="note">${htmlEscape(block.text)}</p>`);
        break;
      case "kv":
        body.push(`<dl>${block.rows.map(([k, v]) => `<dt>${htmlEscape(k)}</dt><dd>${htmlEscape(v)}</dd>`).join("")}</dl>`);
        break;
      case "list":
        body.push(`<ul>${block.items.map((item) => `<li>${htmlEscape(item)}</li>`).join("")}</ul>`);
        break;
      case "table":
        body.push(
          `<div class="table-wrap"><table><thead><tr>${block.head.map((h) => `<th>${htmlEscape(h)}</th>`).join("")}</tr></thead>` +
            `<tbody>${block.rows.map((row) => `<tr>${row.map((cell) => `<td>${htmlEscape(cell)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`,
        );
        break;
      case "cite":
        body.push(
          block.source === null
            ? `<div class="cite"><div class="where">Source for ${htmlEscape(block.label)}: ${NO_CITATION}.</div></div>`
            : `<div class="cite"><div class="where">Source for ${htmlEscape(block.label)}: ${htmlEscape(citeWhere(block.source))}</div>` +
                `<blockquote>${block.source.quote === "" ? "(empty quote in run file)" : htmlEscape(block.source.quote)}</blockquote></div>`,
        );
        break;
    }
  }
  return (
    `<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n` +
    `<meta name="viewport" content="width=device-width, initial-scale=1">\n` +
    `<title>${htmlEscape(title)}</title>\n<style>${REPORT_CSS}</style>\n</head>\n<body>\n<main>\n${body.join("\n")}\n</main>\n</body>\n</html>\n`
  );
}

export function reportFilename(datasetName: string, extension: "html" | "md"): string {
  const safe = datasetName.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "run";
  return `paper-trail-report-${safe}.${extension}`;
}
