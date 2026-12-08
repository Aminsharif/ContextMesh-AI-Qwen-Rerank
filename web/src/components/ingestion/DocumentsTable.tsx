"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ConfirmationDialog } from "@/components/ui/confirmation-dialog";
import { Progress } from "@/components/ui/progress";
import { RefreshCcw, Search } from "lucide-react";
import { useIngestionStore } from "@/store/ingestionStore";
import { DocumentRow } from "@/components/ingestion/DocumentRow";
import { EmptyState } from "@/components/ingestion/EmptyState";
import { ingestionApi } from "@/lib/api";
import { showContactSupportMessage } from "@/lib/contact-support";
import { toast } from "sonner";
import type { DocumentRecord } from "@/types/document";

export function DocumentsTable() {
  const { documents, isLoadingDocuments, fetchDocuments, total, limit } =
    useIngestionStore();
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [type, setType] = useState("all");
  const [sort, setSort] = useState("newest");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(limit);
  const [selectedDocument, setSelectedDocument] = useState<DocumentRecord | null>(
    null,
  );
  const [statusDetail, setStatusDetail] = useState<{
    progress_percent: number;
    error_message?: string | null;
  } | null>(null);
  const [renameTarget, setRenameTarget] = useState<DocumentRecord | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<DocumentRecord | null>(null);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [actionLoadingId, setActionLoadingId] = useState<string | null>(null);
  const sortField = sort === "name" ? undefined : "created_at";
  const order = sort === "oldest" ? "asc" : "desc";

  const fetchParams = useCallback(
    () => ({
      limit: pageSize,
      offset: (page - 1) * pageSize,
      search: debouncedQuery.trim() || undefined,
      status: status === "all" ? undefined : status,
      sort: sortField,
      order: sortField ? order : undefined,
    }),
    [debouncedQuery, order, page, pageSize, sortField, status],
  );

  useEffect(() => {
    setPage(1);
  }, [debouncedQuery, status, sort, pageSize]);

  useEffect(() => {
    const handle = window.setTimeout(() => {
      setDebouncedQuery(query);
    }, 300);
    return () => window.clearTimeout(handle);
  }, [query]);

  useEffect(() => {
    fetchDocuments({
      ...fetchParams(),
    });
  }, [fetchDocuments, fetchParams]);

  useEffect(() => {
    const hasProcessing = documents.some((doc) => doc.status === "Processing");
    if (!hasProcessing) return;
    const intervalId = window.setInterval(() => {
      fetchDocuments({
        ...fetchParams(),
        silent: true,
      });
    }, 4000);
    return () => {
      window.clearInterval(intervalId);
    };
  }, [documents, fetchDocuments, fetchParams]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages);
    }
  }, [page, totalPages]);

  const filtered = useMemo(() => {
    const next = documents.filter((doc) =>
      type === "all" ? true : doc.type === type,
    );
    if (sort === "name") {
      return [...next].sort((a, b) => a.name.localeCompare(b.name));
    }
    return next;
  }, [documents, sort, type]);

  useEffect(() => {
    if (!selectedDocument) return;
    let isActive = true;
    setStatusDetail(null);
    ingestionApi
      .status(selectedDocument.id)
      .then((data) => {
        if (!isActive) return;
        const detail = data as {
          progress_percent?: number;
          error_message?: string | null;
        };
        setStatusDetail({
          progress_percent: detail.progress_percent ?? 0,
          error_message: detail.error_message ?? null,
        });
      })
      .catch((error) => {
        if (!isActive) return;
        toast.error(
          error instanceof Error ? error.message : "Failed to load document status.",
        );
      });
    return () => {
      isActive = false;
    };
  }, [selectedDocument]);

  const startRename = (_document: DocumentRecord) => {
    showContactSupportMessage("Renaming", "a document");
  };

  const handleReindex = async (document: DocumentRecord) => {
    setActionLoadingId(document.id);
    try {
      await ingestionApi.reindex(document.id);
      toast.success("Reindex started.");
      await fetchDocuments(fetchParams());
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to reindex document.",
      );
    } finally {
      setActionLoadingId(null);
    }
  };

  const handleRename = async () => {
    if (!renameTarget) return;
    const nextName = renameValue.trim();
    if (!nextName) {
      toast.error("File name is required.");
      return;
    }
    setActionLoadingId(renameTarget.id);
    try {
      await ingestionApi.rename(renameTarget.id, nextName);
      toast.success("Document renamed.");
      setRenameTarget(null);
      await fetchDocuments(fetchParams());
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to rename document.",
      );
    } finally {
      setActionLoadingId(null);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setActionLoadingId(deleteTarget.id);
    try {
      await ingestionApi.delete(deleteTarget.id);
      toast.success("Document deleted.");
      setDeleteDialogOpen(false);
      setDeleteTarget(null);
      await fetchDocuments(fetchParams());
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to delete document.",
      );
    } finally {
      setActionLoadingId(null);
    }
  };

  return (
    <div
      className="rounded-3xl overflow-hidden overflow-x-auto"
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
        boxShadow: "0 10px 40px -15px rgba(0, 0, 0, 0.15)",
      }}
    >
      <div className="space-y-8 p-8">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div
            className="group relative flex flex-1 items-center gap-3 rounded-xl border px-4 py-2.5 transition-all focus-within:ring-1 focus-within:ring-[var(--chat-accent)]"
            style={{
              borderColor: "var(--chat-border-strong)",
              backgroundColor: "var(--chat-main)",
            }}
          >
            <Search className="size-4 text-[var(--chat-text-tertiary)] transition-colors group-focus-within:text-[var(--chat-accent)]" />
            <Input
              placeholder="Search documents by name..."
              className="h-auto border-none bg-transparent p-0 text-sm shadow-none focus-visible:ring-0 placeholder:text-[var(--chat-text-tertiary)]"
              style={{ color: "var(--chat-text-primary)" }}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </div>
          <div className="flex w-full flex-wrap gap-2 lg:w-auto">
            <Select value={status} onValueChange={setStatus}>
              <SelectTrigger className="w-full sm:w-[160px]">
                <SelectValue placeholder="Status" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Statuses</SelectItem>
                <SelectItem value="Completed">Completed</SelectItem>
                <SelectItem value="Processing">Processing</SelectItem>
                <SelectItem value="Failed">Failed</SelectItem>
              </SelectContent>
            </Select>
            <Select value={type} onValueChange={setType}>
              <SelectTrigger className="w-full sm:w-[150px]">
                <SelectValue placeholder="Type" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Types</SelectItem>
                <SelectItem value="PDF">PDF</SelectItem>
                <SelectItem value="DOCX">DOCX</SelectItem>
                <SelectItem value="URL">URL</SelectItem>
                <SelectItem value="Crawl">Crawl</SelectItem>
                <SelectItem value="Text">Text</SelectItem>
              </SelectContent>
            </Select>
            <Select value={sort} onValueChange={setSort}>
              <SelectTrigger className="w-full sm:w-[140px]">
                <SelectValue placeholder="Sort" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="newest">Newest</SelectItem>
                <SelectItem value="oldest">Oldest</SelectItem>
                <SelectItem value="name">Name</SelectItem>
              </SelectContent>
            </Select>
            <Button
              type="button"
              variant="outline"
              onClick={() =>
                fetchDocuments({
                  ...fetchParams(),
                })
              }
              className="w-full gap-2 sm:w-auto"
            >
              <RefreshCcw className="size-4" />
              Refresh
            </Button>
          </div>
        </div>
        {isLoadingDocuments && documents.length === 0 ? (
          <div className="space-y-3">
            {Array.from({ length: 4 }).map((_, index) => (
              <Skeleton key={index} className="h-12 w-full rounded-xl" />
            ))}
          </div>
        ) : filtered.length === 0 ? (
          <EmptyState />
        ) : (
          <div
            className={`overflow-x-auto rounded-2xl border transition-all duration-300 ${isLoadingDocuments ? "opacity-60 grayscale-[0.5]" : "opacity-100"
              }`}
            style={{
              borderColor: "var(--chat-border-strong)",
              backgroundColor: "var(--chat-main)"
            }}
          >
            <table className="min-w-[800px] w-full text-sm border-collapse">
              <thead
                className="text-left text-xs uppercase tracking-widest"
                style={{
                  backgroundColor: "var(--chat-surface-hover)",
                  borderBottom: "1px solid var(--chat-border-strong)",
                  color: "var(--chat-text-tertiary)",
                }}
              >
                <tr>
                  <th className="px-6 py-4 font-bold">Document</th>
                  <th className="px-5 py-4 font-bold">Type</th>
                  <th className="px-5 py-4 font-bold">Size</th>
                  <th className="px-5 py-4 font-bold">Chunks</th>
                  <th className="px-5 py-4 font-bold">Status</th>
                  <th className="px-6 py-4 text-right font-bold">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--chat-border)]">
                {filtered.map((document) => {
                  const rowDisabled =
                    document.status === "Processing" ||
                    actionLoadingId === document.id;
                  return (
                    <DocumentRow
                      key={document.id}
                      document={document}
                      disabled={rowDisabled}
                      onView={(doc) => setSelectedDocument(doc)}
                      onReindex={handleReindex}
                      onRename={startRename}
                      onDelete={() =>
                        showContactSupportMessage("Deleting", "a document")
                      }
                    />
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {total > 0 ? (
          <div className="flex flex-col gap-3 text-sm md:flex-row md:items-center md:justify-between" style={{ color: "var(--chat-text-tertiary)" }}>
            <div style={{ color: "var(--chat-text-tertiary)" }}>Total files: {total}</div>
            <div className="flex flex-wrap items-center gap-2" style={{ color: "var(--chat-text-tertiary)" }}>
              <Label className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>Rows</Label>
              <select
                className="h-9 rounded-md border px-2 text-xs"
                style={{
                  backgroundColor: "var(--chat-surface-hover)",
                  borderColor: "var(--chat-border-strong)",
                  color: "var(--chat-text-primary)",
                }}
                value={pageSize}
                onChange={(event) => setPageSize(Number(event.target.value))}
              >
                <option value={10}>10</option>
                <option value={20}>20</option>
                <option value={50}>50</option>
              </select>
              <span>
                Page {page} of {totalPages}
              </span>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={page <= 1 || isLoadingDocuments}
                onClick={() => setPage((current) => Math.max(1, current - 1))}
              >
                Previous
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={page >= totalPages || isLoadingDocuments}
                onClick={() =>
                  setPage((current) => Math.min(totalPages, current + 1))
                }
              >
                Next
              </Button>
            </div>
          </div>
        ) : null}
        <Dialog
          open={Boolean(selectedDocument)}
          onOpenChange={(open) => {
            if (!open) {
              setSelectedDocument(null);
              setStatusDetail(null);
            }
          }}
        >
          <DialogContent className="max-w-2xl">
            {selectedDocument && (
              <>
                <DialogHeader>
                  <DialogTitle className="break-words">
                    {selectedDocument.name}
                  </DialogTitle>
                  <DialogDescription>
                    Status: {selectedDocument.status}
                    {statusDetail ? ` · Progress: ${statusDetail.progress_percent}%` : ""}
                  </DialogDescription>
                </DialogHeader>
                {selectedDocument.status === "Processing" ? (
                  <div className="space-y-2">
                    <Progress value={statusDetail?.progress_percent ?? 0} />
                    <p className="text-xs text-muted-foreground">
                      {statusDetail?.progress_percent ?? 0}% complete
                    </p>
                  </div>
                ) : null}
                <div className="grid gap-4 text-sm md:grid-cols-2">
                  <div>
                    <div className="text-muted-foreground">Document ID</div>
                    <div className="break-all">{selectedDocument.id}</div>
                  </div>
                  <div>
                    <div className="text-muted-foreground">File type</div>
                    <div>{selectedDocument.type}</div>
                  </div>
                  <div>
                    <div className="text-muted-foreground">Chunks</div>
                    <div>{selectedDocument.chunks || "-"}</div>
                  </div>
                  <div>
                    <div className="text-muted-foreground">Size</div>
                    <div>{selectedDocument.size}</div>
                  </div>
                  <div>
                    <div className="text-muted-foreground">Uploaded</div>
                    <div>{selectedDocument.uploadedAt}</div>
                  </div>
                  <div className="md:col-span-2">
                    <div className="text-muted-foreground">Source URL</div>
                    <div className="break-all">
                      {selectedDocument.source || "-"}
                    </div>
                  </div>
                  {statusDetail?.error_message ? (
                    <div className="md:col-span-2">
                      <div className="text-muted-foreground">Error</div>
                      <div className="text-destructive">
                        {statusDetail.error_message}
                      </div>
                    </div>
                  ) : null}
                </div>
              </>
            )}
          </DialogContent>
        </Dialog>
        <Dialog
          open={Boolean(renameTarget)}
          onOpenChange={(open) => {
            if (!open) {
              setRenameTarget(null);
            }
          }}
        >
          <DialogContent className="sm:max-w-md">
            <DialogHeader>
              <DialogTitle>Rename document</DialogTitle>
              <DialogDescription>
                Update the file name shown in the document list.
              </DialogDescription>
            </DialogHeader>
            <Input
              value={renameValue}
              onChange={(event) => setRenameValue(event.target.value)}
            />
            <DialogFooter>
              <Button
                variant="outline"
                onClick={() => setRenameTarget(null)}
                disabled={Boolean(renameTarget && actionLoadingId === renameTarget.id)}
              >
                Cancel
              </Button>
              <Button
                onClick={handleRename}
                disabled={Boolean(renameTarget && actionLoadingId === renameTarget.id)}
              >
                Save
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
        <ConfirmationDialog
          open={deleteDialogOpen}
          onOpenChange={setDeleteDialogOpen}
          title="Delete document"
          description={
            deleteTarget
              ? `Delete ${deleteTarget.name}? This action cannot be undone.`
              : "Delete this document? This action cannot be undone."
          }
          confirmText="Delete"
          variant="destructive"
          loading={Boolean(deleteTarget && actionLoadingId === deleteTarget.id)}
          onConfirm={handleDelete}
        />
      </div>
    </div>
  );
}
