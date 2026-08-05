import { create } from "zustand";
import { ingestionApi } from "@/lib/api";
import { formatBytes, formatTimestamp } from "@/lib/ingestion";
import type { DocumentRecord, DocumentStatus, DocumentType } from "@/types/document";
import { toast } from "sonner";

interface IngestionState {
  files: File[];
  documents: DocumentRecord[];
  total: number;
  limit: number;
  offset: number;
  progress: number;
  activeStep: number;
  currentDocumentId: string | null;
  isLoadingDocuments: boolean;
  isUploading: boolean;
  isIngestingUrl: boolean;
  addFiles: (files: File[]) => void;
  removeFile: (index: number) => void;
  clearFiles: () => void;
  setProgress: (progress: number, activeStep?: number) => void;
  setCurrentDocumentId: (documentId: string | null) => void;
  fetchDocuments: (params?: {
    limit?: number;
    offset?: number;
    search?: string;
    status?: string;
    sort?: string;
    order?: string;
    silent?: boolean;
  }) => Promise<void>;
  uploadFiles: () => Promise<void>;
  ingestUrl: (url: string) => Promise<void>;
}

function normalizeStatus(status?: string | null): DocumentStatus {
  const value = status?.toLowerCase() ?? "";
  if (value.includes("fail")) return "Failed";
  if (value.includes("complete") || value.includes("success")) return "Completed";
  return "Processing";
}

function normalizeType(fileType?: string | null, sourceUrl?: string | null): DocumentType {
  if (sourceUrl) return "URL";
  const value = fileType?.toLowerCase() ?? "";
  if (value.includes("pdf")) return "PDF";
  if (value.includes("doc")) return "DOCX";
  if (value.includes("crawl")) return "Crawl";
  return "Text";
}

function mapDocumentRecord(item: {
  id: string;
  file_name?: string | null;
  file_type?: string | null;
  file_size?: number | null;
  source_url?: string | null;
  status?: string | null;
  progress_percent?: number | null;
  chunk_count?: number | null;
  created_at?: string | null;
}) {
  const normalizedStatus = normalizeStatus(item.status);
  const progress = item.progress_percent ?? 0;
  return {
    id: item.id,
    name: item.file_name || item.source_url || "Untitled document",
    size: item.file_size ? formatBytes(item.file_size) : "—",
    chunks: item.chunk_count ?? 0,
    status: progress >= 100 && normalizedStatus === "Processing" ? "Completed" : normalizedStatus,
    progress,
    type: normalizeType(item.file_type, item.source_url),
    uploadedAt: formatTimestamp(item.created_at),
    source: item.source_url ?? undefined,
  } satisfies DocumentRecord;
}

export const useIngestionStore = create<IngestionState>((set, get) => ({
  files: [],
  documents: [],
  total: 0,
  limit: 10,
  offset: 0,
  progress: 0,
  activeStep: 0,
  currentDocumentId: null,
  isLoadingDocuments: false,
  isUploading: false,
  isIngestingUrl: false,
  addFiles: (files) =>
    set((state) => ({
      files: [...state.files, ...files],
    })),
  removeFile: (index) =>
    set((state) => ({
      files: state.files.filter((_, i) => i !== index),
    })),
  clearFiles: () => set({ files: [] }),
  setProgress: (progress, activeStep) =>
    set((state) => ({
      progress,
      activeStep: activeStep ?? state.activeStep,
    })),
  setCurrentDocumentId: (documentId) => set({ currentDocumentId: documentId }),
  fetchDocuments: async (params) => {
    const limit = params?.limit ?? get().limit;
    const offset = params?.offset ?? get().offset;
    const silent = params?.silent;
    if (!silent) {
      set({ isLoadingDocuments: true, limit, offset });
    }
    try {
      const data = await ingestionApi.fetch({
        limit,
        offset,
        search: params?.search,
        status: params?.status,
        sort: params?.sort,
        order: params?.order,
      });
      if (Array.isArray((data as { items?: unknown })?.items)) {
        const response = data as { items: unknown[]; total?: number; limit?: number; offset?: number };
        const items = response.items;
        set({
          documents: items.map((item) =>
            mapDocumentRecord(item as Parameters<typeof mapDocumentRecord>[0]),
          ),
          total: response.total ?? items.length,
          limit: response.limit ?? limit,
          offset: response.offset ?? offset,
        });
      } else if (Array.isArray(data)) {
        set({
          documents: data.map((item) =>
            mapDocumentRecord(item as Parameters<typeof mapDocumentRecord>[0]),
          ),
          total: data.length,
        });
      } else {
        set({ documents: [], total: 0 });
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load documents.");
      set({ documents: [], total: 0 });
    } finally {
      if (!silent) {
        set({ isLoadingDocuments: false });
      }
    }
  },
  uploadFiles: async () => {
    const { files } = get();
    if (!files.length) return;
    set({ isUploading: true, progress: 8, activeStep: 0 });
    let completed = 0;
    for (const file of files) {
      try {
        const response = (await ingestionApi.upload(file)) as { document_id?: string };
        if (response?.document_id) {
          get().setCurrentDocumentId(response.document_id);
        }
        completed += 1;
        const progress = 8 + Math.round((completed / files.length) * 60);
        set({ progress, activeStep: 2 });
      } catch (error) {
        toast.error(
          error instanceof Error ? error.message : `Failed to upload ${file.name}.`,
        );
        set({ progress: 18, activeStep: 1 });
      }
    }
    await get().fetchDocuments();
    set({
      files: [],
      isUploading: false,
    });
  },
  ingestUrl: async (url) => {
    if (!url.trim()) return;
    set({ isIngestingUrl: true, progress: 10, activeStep: 0 });
    try {
      const response = (await ingestionApi.ingestUrl({ url: url.trim() })) as {
        document_id?: string;
      };
      if (response?.document_id) {
        get().setCurrentDocumentId(response.document_id);
      }
      set({ progress: 20, activeStep: 1 });
      await get().fetchDocuments();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to ingest URL.");
      set({ progress: 0, activeStep: 0 });
    } finally {
      set({ isIngestingUrl: false });
    }
  },
}));
