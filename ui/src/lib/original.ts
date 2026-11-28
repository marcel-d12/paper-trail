// From a citation to the original record. The cockpit server serves this UI under `/ui/` and offers
// a view of every cited source with the passage marked at `/source`. The static preview has no
// server behind it, so there the link does not exist. The UI itself fetches nothing: it is a link.

import type { Source } from "../types";

/** The words of the link, the same wherever it appears. */
export const ORIGINAL_LINK_TEXT = "Open the original, passage marked";

/** True when the page is served by the cockpit, which also serves the originals. */
export function servedByCockpit(pathname: string = window.location.pathname): boolean {
  return pathname.startsWith("/ui/");
}

/**
 * The cockpit's view of a cited source, or null where no server is behind the page. Every value is
 * percent-encoded; the names and the source type are the run file's own.
 */
export function originalUrl(source: Source, pathname: string = window.location.pathname): string | null {
  if (!servedByCockpit(pathname)) return null;
  const parts: [string, string][] = [
    ["type", source.source_type],
    ["id", source.id],
    ["unit", source.locator.unit],
    ["value", source.locator.value],
    ["q", source.quote],
    ["tx", source.transaction_id ?? ""],
  ];
  return `/source?${parts.map(([name, value]) => `${name}=${encodeURIComponent(value)}`).join("&")}`;
}
