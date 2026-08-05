import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

type VectorChunk = {
  id: string;
  provider: string;
  index_name: string;
  document_id?: string | null;
  user_id?: string | null;
  file_name?: string | null;
  source_type?: string | null;
  chunk_id?: string | null;
  chunk_index?: string | number | null;
  prev_chunk?: string | null;
  next_chunk?: string | null;
  section?: string | null;
  content_type?: string | null;
  token_count?: number | null;
  embedding_model?: string | null;
  indexed_at?: string | null;
  chunk_text?: string | null;
  staging?: boolean | null;
  metadata?: Record<string, unknown>;
};

interface VectorChunkModalProps {
  chunk: VectorChunk | null;
  onOpenChange: (open: boolean) => void;
}

export function VectorChunkModal({ chunk, onOpenChange }: VectorChunkModalProps) {
  const formatChunkTextFull = (value?: string | null) => {
    const text = (value ?? "").trim();
    if (!text) return "—";
    return text;
  };

  const metadataValue = (
    c: VectorChunk,
    key: keyof Pick<
      VectorChunk,
      | "source_type"
      | "document_id"
      | "chunk_id"
      | "chunk_index"
      | "prev_chunk"
      | "next_chunk"
      | "section"
      | "content_type"
      | "token_count"
      | "embedding_model"
      | "indexed_at"
    >,
  ) => {
    const direct = c[key];
    if (direct !== undefined && direct !== null && String(direct).trim() !== "") {
      return String(direct);
    }
    const nested = c.metadata?.[key];
    if (nested === undefined || nested === null) {
      return "—";
    }
    const text = String(nested).trim();
    return text ? text : "—";
  };

  return (
    <Dialog open={Boolean(chunk)} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] w-[calc(100vw-1.5rem)] max-w-3xl overflow-y-auto p-4 sm:w-full sm:p-6 bg-[var(--chat-surface)] border-[var(--chat-border)]">
        {chunk ? (
          <>
            <DialogHeader>
              <DialogTitle className="break-words text-[var(--chat-text-primary)]">
                {chunk.file_name || "Chunk details"}
              </DialogTitle>
              <DialogDescription className="break-words text-[var(--chat-text-tertiary)]">
                {chunk.provider || "—"} · {chunk.index_name || "—"}
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-4">
              <div className="grid gap-3 text-sm sm:grid-cols-2 mt-2">
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Stage</p>
                  <p className="font-medium text-[var(--chat-text-secondary)]">
                    {chunk.staging === null || chunk.staging === undefined
                      ? "—"
                      : chunk.staging
                        ? "Staging"
                        : "Production"}
                  </p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Source Type</p>
                  <p className="font-medium text-[var(--chat-text-secondary)]">{metadataValue(chunk, "source_type")}</p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Document ID</p>
                  <p className="font-medium text-[var(--chat-text-secondary)] break-all">
                    {metadataValue(chunk, "document_id")}
                  </p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Chunk ID</p>
                  <p className="font-medium text-[var(--chat-text-secondary)] break-all">
                    {metadataValue(chunk, "chunk_id")}
                  </p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Chunk Index</p>
                  <p className="font-medium text-[var(--chat-text-secondary)]">{metadataValue(chunk, "chunk_index")}</p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Previous Chunk</p>
                  <p className="font-medium text-[var(--chat-text-secondary)] break-all">
                    {metadataValue(chunk, "prev_chunk")}
                  </p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Next Chunk</p>
                  <p className="font-medium text-[var(--chat-text-secondary)] break-all">
                    {metadataValue(chunk, "next_chunk")}
                  </p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Section</p>
                  <p className="font-medium text-[var(--chat-text-secondary)]">{metadataValue(chunk, "section")}</p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Content Type</p>
                  <p className="font-medium text-[var(--chat-text-secondary)]">{metadataValue(chunk, "content_type")}</p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Token Count</p>
                  <p className="font-medium text-[var(--chat-text-secondary)]">{metadataValue(chunk, "token_count")}</p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Embedding Model</p>
                  <p className="font-medium text-[var(--chat-text-secondary)]">{metadataValue(chunk, "embedding_model")}</p>
                </div>
                <div className="rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] p-3 sm:col-span-2">
                  <p className="text-xs text-[var(--chat-text-tertiary)] mb-1">Indexed At</p>
                  <p className="font-medium text-[var(--chat-text-secondary)]">{metadataValue(chunk, "indexed_at")}</p>
                </div>
              </div>
              <div className="space-y-2">
                <p className="text-sm font-medium text-[var(--chat-text-primary)]">Full Chunk</p>
                <div className="max-h-[45vh] overflow-y-auto rounded-xl border border-[var(--chat-border)] bg-[var(--chat-surface-hover)] p-3 text-sm text-[var(--chat-text-secondary)] whitespace-pre-wrap break-words">
                  {formatChunkTextFull(chunk.chunk_text)}
                </div>
              </div>
            </div>
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
