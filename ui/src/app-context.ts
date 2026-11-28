import { createContext, useContext } from "react";
import type { SessionDecisions, SessionVerdict } from "./lib/decisions";
import type { View } from "./lib/view";
import type { RelationTargetType, Source } from "./types";

export type TabId = "overview" | "cases" | "next" | "ledger" | "events" | "cleared" | "report";

/** What the source panel on the right shows. */
export type PanelTarget =
  | { kind: "source"; source: Source }
  | { kind: "ref"; id: string }
  | { kind: "relation"; from_user_id: string; to_type: RelationTargetType; to_id: string };

export interface AppState {
  view: View;
  /** Decisions made in this session; they override the recorded ones for display only. */
  session: SessionDecisions;
  auditor: string;
  selectedPersonId: string | null;
  openSource: (source: Source) => void;
  openRef: (id: string) => void;
  openRelation: (fromUserId: string, toType: RelationTargetType, toId: string) => void;
  /** Opens the case file of a person: with a case ID that case is the open one, else the person's strongest. */
  openPerson: (personId: string, caseId?: string) => void;
  goToStep: (step: number) => void;
  goToTab: (tab: TabId) => void;
  /** `null` removes this session's decision, so the recorded one (if any) shows again. */
  decide: (key: string, verdict: SessionVerdict | null, note?: string | null) => void;
}

export const AppContext = createContext<AppState | null>(null);

export function useApp(): AppState {
  const value = useContext(AppContext);
  if (!value) throw new Error("useApp must be used inside the app");
  return value;
}
