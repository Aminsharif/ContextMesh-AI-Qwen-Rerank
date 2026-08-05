import { Database } from "lucide-react";

export function IngestionHeader() {
  return (
    <div
      className="flex flex-col gap-4 rounded-xl p-4 sm:flex-row sm:items-center sm:justify-between sm:p-5"
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
        boxShadow: "0 2px 10px -2px rgba(0, 0, 0, 0.05)",
      }}
    >
      <div className="flex items-center gap-4">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border bg-gradient-to-br from-[var(--chat-accent)] to-[#008080] shadow-md shadow-[var(--chat-accent-soft)]">
          <Database className="h-5 w-5 text-white" />
        </div>
        <div className="space-y-0.5">
          <h1 className="text-lg font-semibold tracking-tight sm:text-xl" style={{ color: "var(--chat-text-primary)" }}>
            Document Ingestion
          </h1>
          <p className="max-w-2xl text-xs sm:text-sm leading-relaxed" style={{ color: "var(--chat-text-tertiary)" }}>
            Expand your AI's intelligence. Upload local files, scrape public URLs, or set up scheduled crawls to build a robust knowledge base.
          </p>
        </div>
      </div>
    </div>
  );
}
