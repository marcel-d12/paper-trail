// Report export: one self-contained file listing each person, status, calculation and cited
// sources, plus the auditor's decisions as JSON. Everything is built in the browser.

import { useMemo, useState } from "react";
import { useApp } from "../app-context";
import { exportDecisions } from "../lib/decisions";
import { nowStamp, plural } from "../lib/format";
import { downloadText } from "../lib/load";
import { buildReport, reportFilename, toHtml, toMarkdown } from "../lib/report";
import { Card } from "./bits";

const MAX_PREVIEW = 200_000;

export function ReportView() {
  const { view, session, goToStep } = useApp();
  const [format, setFormat] = useState<"markdown" | "html">("markdown");
  const { run } = view;

  // The preview carries no export time, so it only changes when the content does.
  const blocks = useMemo(() => buildReport(view, session, run.dataset.generated_at), [view, session, run]);
  const preview = useMemo(
    () => (format === "markdown" ? toMarkdown(blocks) : toHtml(blocks, `Paper Trail report: ${run.dataset.name}`)),
    [blocks, format, run.dataset.name],
  );
  const sessionCount = Object.keys(session).length;
  // A long report is cut in the Markdown preview only; the downloads are always complete.
  const shownPreview = format === "markdown" && preview.length > MAX_PREVIEW ? preview.slice(0, MAX_PREVIEW) : preview;

  const download = (kind: "html" | "md") => {
    const stamped = buildReport(view, session, nowStamp());
    if (kind === "html") {
      downloadText(reportFilename(run.dataset.name, "html"), toHtml(stamped, `Paper Trail report: ${run.dataset.name}`), "text/html");
    } else {
      downloadText(reportFilename(run.dataset.name, "md"), toMarkdown(stamped), "text/markdown");
    }
  };
  const downloadDecisions = () => {
    const name = reportFilename(run.dataset.name, "md").replace(/^paper-trail-report-/, "paper-trail-decisions-").replace(/\.md$/, ".json");
    downloadText(name, `${JSON.stringify(exportDecisions(run, session, nowStamp()), null, 1)}\n`, "application/json");
  };

  return (
    <div>
      <div className="view-head">
        <h2>Report export</h2>
        <p>
          One self-contained file: each person with status, the suspicion calculation, the amount formula and every cited
          source with its verbatim quote. It reflects the state on screen and the auditor's decisions.
        </p>
      </div>
      {!view.isFinal && (
        <div className="banner">
          <div>
            <div className="banner-title">The report would show step {view.state.step} of {view.state.total}, not the final state.</div>
            Move the replay to the last step for the final report.
          </div>
          <span className="spacer" />
          <button type="button" className="btn small" onClick={() => goToStep(view.state.total)}>
            Go to the last step
          </button>
        </div>
      )}
      <Card
        title="Download"
        hint={
          sessionCount === 0
            ? "decisions: as recorded in the run file"
            : `includes ${plural(sessionCount, "decision")} made in this session`
        }
      >
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          <button type="button" className="btn primary" onClick={() => download("html")}>
            Report as HTML
          </button>
          <button type="button" className="btn" onClick={() => download("md")}>
            Report as Markdown
          </button>
          <button type="button" className="btn" onClick={downloadDecisions}>
            Auditor decisions as JSON
          </button>
        </div>
        <p className="small muted" style={{ marginTop: 8 }}>
          The files are written by the browser; nothing is uploaded. The decisions file lists recorded decisions and those of
          this session, each with who, when and the note, for the engine to take over.
        </p>
      </Card>
      <Card
        title="Preview"
        actions={
          <span style={{ display: "inline-flex", gap: 4 }}>
            <button type="button" className="btn small" aria-pressed={format === "markdown"} onClick={() => setFormat("markdown")}>
              Markdown
            </button>
            <button type="button" className="btn small" aria-pressed={format === "html"} onClick={() => setFormat("html")}>
              HTML
            </button>
          </span>
        }
      >
        {format === "markdown" ? (
          <>
            <pre className="preview" tabIndex={0} aria-label="Report preview (Markdown)">
              {shownPreview}
            </pre>
            {shownPreview.length < preview.length && (
              <p className="small muted" style={{ marginTop: 6 }}>
                The preview shows the first {MAX_PREVIEW.toLocaleString("en-GB")} of {preview.length.toLocaleString("en-GB")} characters;
                the downloaded report is complete.
              </p>
            )}
          </>
        ) : (
          // The report is static, escaped HTML; the sandbox keeps it from running anything regardless.
          <iframe className="preview-frame" sandbox="" srcDoc={preview} title="Report preview (HTML)" />
        )}
      </Card>
    </div>
  );
}
