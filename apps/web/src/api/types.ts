/**
 * API shapes used by the web app. These mirror the response models in
 * apps/api/src/coverage_api/schemas.py under the same names, until
 * @coverage/api-types is generated from the API's OpenAPI schema; then each
 * becomes an alias of the generated type.
 */

export type MutationId =
  "M1" | "M2" | "M3" | "M4" | "M5" | "M6" | "M7" | "M8" | "M9" | "M10" | "M11" | "M12";

export type Result = "detected" | "missed" | "error" | "not_supported";

export type Verdict = "valid" | "invalid" | "error";

export interface MatrixColumnOut {
  key: string;
  display_name: string;
}

export interface MatrixCellOut {
  mutation: MutationId;
  verifier: string;
  run_id: number | null;
  result: Result | null;
  baseline_verdict: Verdict | null;
  manual: boolean;
  capability_confirmed: boolean;
  finished_at: string | null;
}

export interface ColumnSummaryOut {
  verifier: string;
  baseline_verdict: Verdict | null;
  counts: boolean;
  detected: number;
  missed: number;
  errors: number;
  not_supported: number;
  supported: number;
}

export interface RowSummaryOut {
  mutation: MutationId;
  detected: number;
  supported: number;
}

export interface MatrixOut {
  run_set_id: number;
  profile: { hash_algorithm: "sha256" | "sha512"; signature_form: "cms" | "raw" };
  source_digest: string | null;
  rows: MutationId[];
  columns: MatrixColumnOut[];
  cells: MatrixCellOut[];
  column_summaries: ColumnSummaryOut[];
  row_summaries: RowSummaryOut[];
  detected_total: number;
  supported_total: number;
}

export interface PlanVerifierOut {
  key: string;
  version: string;
  mode: "automated" | "manual";
}
