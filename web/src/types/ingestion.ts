export type IngestionStep =
  | "Uploaded"
  | "Extracted"
  | "Chunked"
  | "Embedded"
  | "Stored";

export type StepStatus = "completed" | "active" | "pending";

export interface IngestionProgress {
  progress: number;
  activeStep: number;
}
