// Loading a run file. The UI has no backend: the default run is a static file next to the page,
// any other run comes from the file picker or a drop. Nothing else is ever fetched.

import type { Run } from "../types";
import { buildView, personsWithLinks, requestBudget } from "./view";

export const DEFAULT_RUN_URL = "./run.json";

/**
 * `?run=practice.json` loads another run file that sits next to the page. Only a plain file name
 * is accepted, so the page can never be pointed at another host or folder.
 */
export function runUrlFromQuery(search: string): string {
  const name = new URLSearchParams(search).get("run");
  return name !== null && /^[A-Za-z0-9][A-Za-z0-9._-]*\.json$/.test(name) ? `./${name}` : DEFAULT_RUN_URL;
}

export type ParseResult = { ok: true; run: Run } | { ok: false; errors: string[] };

const ARRAY_KEYS = [
  "persons",
  "users",
  "cases",
  "signals",
  "evidence",
  "person_case_links",
  "request_ledger",
  "next_requests",
  "events",
  "relations",
] as const;

/**
 * A shallow check of the top-level shape (the engine validates against the JSON Schema; this only
 * keeps an obviously wrong file from reaching the views).
 */
export function checkRun(value: unknown): ParseResult {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return { ok: false, errors: ["The file is not a JSON object."] };
  }
  const obj = value as Record<string, unknown>;
  const errors: string[] = [];
  if (obj.contract_version !== "0") {
    errors.push(`contract_version is ${JSON.stringify(obj.contract_version)}; this UI reads contract version "0".`);
  }
  for (const key of ARRAY_KEYS) {
    if (!Array.isArray(obj[key])) errors.push(`"${key}" is missing or not a list.`);
  }
  const dataset = obj.dataset as Record<string, unknown> | undefined;
  if (!dataset || typeof dataset !== "object" || typeof dataset.name !== "string") {
    errors.push('"dataset" is missing or has no name.');
  }
  const thresholds = obj.thresholds as Record<string, unknown> | undefined;
  if (
    !thresholds ||
    typeof thresholds !== "object" ||
    typeof thresholds.accuse_min_probability !== "number" ||
    typeof thresholds.accuse_min_proof_level !== "number"
  ) {
    errors.push('"thresholds" is missing or incomplete.');
  }
  if (typeof obj.request_cap !== "number") errors.push('"request_cap" is missing or not a number.');
  if (obj.materiality === undefined) errors.push('"materiality" is missing (it may be null, but must be present).');
  if (errors.length > 0) return { ok: false, errors };

  // Dry run of everything the page computes outside its views: index, replay at the first and the
  // last step, request budget. A file with a malformed item fails here, with the previous run
  // still on screen, instead of taking the page down.
  const run = obj as unknown as Run;
  try {
    for (const step of [0, run.events.length]) {
      const view = buildView(run, step);
      requestBudget(view);
      personsWithLinks(view);
    }
  } catch (error) {
    return {
      ok: false,
      errors: [
        `The file does not follow data contract v0 and cannot be replayed (${error instanceof Error ? error.message : String(error)}). Validate it against contract/schema.json.`,
      ],
    };
  }
  return { ok: true, run };
}

export function parseRunText(text: string): ParseResult {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch (error) {
    return { ok: false, errors: [`The file is not valid JSON: ${error instanceof Error ? error.message : String(error)}`] };
  }
  return checkRun(value);
}

export async function fetchRun(url: string): Promise<ParseResult> {
  try {
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) return { ok: false, errors: [`${url} could not be loaded (HTTP ${response.status}).`] };
    return parseRunText(await response.text());
  } catch (error) {
    return {
      ok: false,
      errors: [`${url} could not be loaded: ${error instanceof Error ? error.message : String(error)}`],
    };
  }
}

/** Offers `text` as a file download. Runs entirely in the browser. */
export function downloadText(filename: string, text: string, mime: string): void {
  const blob = new Blob([text], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
