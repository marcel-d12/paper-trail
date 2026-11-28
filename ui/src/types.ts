// Types of the run file, written by hand from contract/schema.json (data contract v0).
// One JSON file per run; the UI renders any file of this shape. Fields marked optional were added
// to v0 after the first version (CONTRACT.md, "Changes"); files without them stay valid.

export type SourceType = "free_file" | "requested_document" | "ledger";
export type LocatorUnit = "line" | "page" | "cell" | "row";

/** One citation. The same shape for free files, requested documents and ledger rows. */
export interface Source {
  source_type: SourceType;
  /** File path relative to the dataset folder, document ID, or ledger table name. */
  id: string;
  transaction_id: string | null;
  locator: { unit: LocatorUnit; value: string };
  /** Copied from the source by code, never typed by a model. */
  quote: string;
}

export type Verdict = "accepted" | "rejected";

export interface Decision {
  verdict: Verdict;
  by: string;
  ts: string;
  note: string | null;
}

export interface Materiality {
  currency: string;
  overall: number;
  performance: number | null;
  trivial: number | null;
  source: Source;
}

export interface Thresholds {
  accuse_min_probability: number;
  accuse_min_proof_level: number;
}

export interface Person {
  person_id: string;
  name: string;
  employee_number: string;
  role: string | null;
  department: string | null;
  source: Source;
}

/** A ledger user ID. Kept separate from the person; the mapping is an explicit, cited step. */
export interface User {
  user_id: string;
  person_id: string | null;
  mapping_source: Source | null;
  keyboard_proof_needed: string | null;
}

export interface AmountTerm {
  label: string;
  amount: number;
  sign: 1 | -1;
  source: Source;
}

export interface Amount {
  currency: string;
  net: number;
  vat: number;
  gross: number;
  expression: string;
  terms: AmountTerm[];
}

export type CaseKind = "cash_out" | "profit_overstated" | "control_breach";
export type CaseQueue = "fraud_candidate" | "error_no_benefit" | "cleared";

export interface Case {
  case_id: string;
  title: string;
  kind: CaseKind;
  queue: CaseQueue;
  summary: string;
  amount: Amount | null;
  materiality_ratio: number | null;
  standard_refs: { standard: string; url: string | null }[];
}

export type ExonerationResult =
  | "pending"
  | "not_testable"
  | "innocent_explanation_holds"
  | "innocent_explanation_refuted";

export interface ExonerationTest {
  name: string;
  result: ExonerationResult;
  reason: string;
  sources: Source[];
}

export interface Signal {
  signal_id: string;
  case_id: string;
  rule: string;
  statement: string;
  user_ids: string[];
  sources: Source[];
  exoneration_test: ExonerationTest;
}

export type EvidenceKind =
  | "ledger_line"
  | "free_document"
  | "requested_document"
  | "reconciliation"
  | "absence_check";

export type VerificationMethod =
  | "copied_from_text"
  | "matches_ledger"
  | "second_independent_read"
  | "unverified"
  | "unreadable";

export interface Evidence {
  evidence_id: string;
  case_id: string;
  kind: EvidenceKind;
  statement: string;
  /** A document counts only for the user ID it points to. */
  points_to_user_id: string | null;
  source: Source;
  verification: { method: VerificationMethod; usable: boolean };
  auditor_decision: Decision | null;
}

export interface LikelihoodRatio {
  name: string;
  ratio: number;
  signal_id: string | null;
  evidence_id: string | null;
}

export type LinkStatus = "candidate" | "cleared" | "ready_to_accuse" | "accused";

/** Why the proof level is what it is: one step per level reached. */
export interface ProofStep {
  level: number;
  statement: string;
  evidence_ids: string[];
  signal_ids: string[];
}

/** The only place where suspicion and proof level are stored. */
export interface PersonCaseLink {
  person_id: string;
  case_id: string;
  user_id: string;
  suspicion: {
    prior_odds: number;
    likelihood_ratios: LikelihoodRatio[];
    posterior_probability: number;
  };
  proof_level: number;
  proof_evidence_ids: string[];
  status: LinkStatus;
  cleared_reason: string | null;
  auditor_decision: Decision | null;
  proof_steps?: ProofStep[];
  /** A remark computed with the level, e.g. that the person is named only in a routine role. */
  proof_note?: string;
}

interface LedgerBase {
  ts: string;
  case: string;
}

export interface LedgerSent extends LedgerBase {
  event: "sent";
  transaction_id: string;
  reason: string;
  expected: string | null;
}
export interface LedgerReceived extends LedgerBase {
  event: "received";
  transaction_id: string;
  empty: boolean;
}
export interface LedgerOutcome extends LedgerBase {
  event: "outcome";
  transaction_id: string;
  outcome: string;
}
export interface LedgerVoided extends LedgerBase {
  event: "voided";
  transaction_id: string;
  reason: string;
  leaderboard_count: number;
  counted_cases: string[];
}
export interface LedgerAccusationSent extends LedgerBase {
  event: "accusation_sent";
  name: string;
  employee_id: string;
  transaction_ids: string[];
  document_ids: string[];
  reasoning: string;
}
export interface LedgerAccusationAnswer extends LedgerBase {
  event: "accusation_answer";
  answer: unknown;
  employee_id: string;
}

/** Exactly the lines the sample client appends to its request ledger. */
export type RequestLedgerEntry =
  | LedgerSent
  | LedgerReceived
  | LedgerOutcome
  | LedgerVoided
  | LedgerAccusationSent
  | LedgerAccusationAnswer;

export interface NextRequest {
  transaction_id: string;
  reason: string;
  expected: string;
  /**
   * The ranking score. Where the run file gives the factors: (expected_persons + optimism_bonus) ×
   * damage_weight, or probability × damage_weight in files written before `expected_persons` existed.
   */
  expected_gain: number;
  cost: number;
  moves_person_ids: string[];
  /** Suspicion of the case this entry belongs to (highest open link). */
  probability?: number;
  /** Sum of the case's flagged ledger entries. */
  flagged_amount?: number;
  /** Weight by financial damage; 1 for a pure control breach. */
  damage_weight?: number;
  /** True when the case already has documents and is not yet proven. */
  follow_up?: boolean;
  /** Persons one more request is expected to find in this case; the stop rule looks at this number. */
  expected_persons?: number;
  /** Added to `expected_persons` while the kind of case has no answer yet. */
  optimism_bonus?: number;
  /** True when `expected_persons` is below the engine's stop value. */
  below_stop_line?: boolean;
  /** The kind of case; answers to one case move the other open cases of its family. */
  family?: string;
  /** What answered requests have shown about the family so far. */
  family_evidence?: string;
  /** Answered requests this case already has. */
  answers_held?: number;
}

export type EventType =
  | "signal_found"
  | "exoneration_tested"
  | "request_proposed"
  | "request_made"
  | "document_read"
  | "probability_changed"
  | "proof_level_changed"
  | "person_cleared"
  | "person_accused"
  | "auditor_decision";

/** One step of the append-only engine log. */
export interface RunEvent {
  seq: number;
  ts: string;
  type: EventType;
  person_id: string | null;
  case_id: string | null;
  /** IDs of signals, evidence items or transactions this step touches. */
  refs: string[];
  summary: string;
  data: Record<string, unknown>;
}

export type RelationTargetType = "user" | "vendor" | "customer";

/** One edge of the person network. */
export interface Relation {
  from_user_id: string;
  to_type: RelationTargetType;
  to_id: string;
  kind: string;
  count: number;
  source: Source | null;
}

export interface Run {
  contract_version: "0";
  dataset: { name: string; synthetic: boolean; generated_at: string };
  materiality: Materiality | null;
  thresholds: Thresholds;
  persons: Person[];
  users: User[];
  cases: Case[];
  signals: Signal[];
  evidence: Evidence[];
  person_case_links: PersonCaseLink[];
  request_ledger: RequestLedgerEntry[];
  request_cap: number;
  next_requests: NextRequest[];
  events: RunEvent[];
  relations: Relation[];
}
