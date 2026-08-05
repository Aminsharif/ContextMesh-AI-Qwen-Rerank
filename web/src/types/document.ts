export type DocumentStatus = "Completed" | "Processing" | "Failed";

export type DocumentType = "PDF" | "DOCX" | "URL" | "Crawl" | "Text";

export interface DocumentRecord {
  id: string;
  name: string;
  size: string;
  chunks: number;
  status: DocumentStatus;
  progress: number;
  type: DocumentType;
  uploadedAt: string;
  source?: string;
}
