"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { EmptyState } from "@/components/ui/empty-state";
import { SkeletonTable } from "@/components/ui/skeleton-table";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/data-table";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ingestionApi } from "@/lib/api";
import { GitBranch, RefreshCw } from "lucide-react";

type AdminDocumentItem = {
  id: string;
  file_name?: string | null;
  file_type?: string | null;
  status?: string | null;
  chunk_count?: number | null;
  updated_at?: string | null;
};

type DocumentVersionItem = {
  id: string;
  version_no: number;
  is_active: boolean;
  validation_passed: boolean;
  lifecycle_stage: string;
  promotion_status: string;
  created_at: string;
};

export default function AdminDocumentsPage() {
  const [documents, setDocuments] = useState<AdminDocumentItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [promoteTargets, setPromoteTargets] = useState<Record<string, string>>({});
  const [activePromoteId, setActivePromoteId] = useState<string | null>(null);
  const [versionsByDocument, setVersionsByDocument] = useState<Record<string, DocumentVersionItem[]>>({});
  const [loadingVersionsByDocument, setLoadingVersionsByDocument] = useState<Record<string, boolean>>({});

  const loadDocuments = useCallback(async () => {
    setIsLoading(true);
    try {
      const payload = await ingestionApi.fetch({
        limit: 100,
        search: search.trim() || undefined,
        sort: "updated_at",
        order: "desc",
      });
      const items = Array.isArray((payload as { items?: unknown })?.items)
        ? ((payload as { items: unknown[] }).items as AdminDocumentItem[])
        : (Array.isArray(payload) ? (payload as AdminDocumentItem[]) : []);
      setDocuments(items);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load documents.");
    } finally {
      setIsLoading(false);
    }
  }, [search]);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  const loadVersions = useCallback(async (documentId: string) => {
    if (versionsByDocument[documentId] || loadingVersionsByDocument[documentId]) {
      return;
    }
    setLoadingVersionsByDocument((prev) => ({ ...prev, [documentId]: true }));
    try {
      const payload = await ingestionApi.versions(documentId);
      const versions = Array.isArray(payload) ? (payload as DocumentVersionItem[]) : [];
      setVersionsByDocument((prev) => ({ ...prev, [documentId]: versions }));
      const active = versions.find((item) => item.is_active) ?? versions[0];
      if (active) {
        setPromoteTargets((prev) => ({
          ...prev,
          [documentId]: prev[documentId] || active.id,
        }));
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load versions.");
    } finally {
      setLoadingVersionsByDocument((prev) => ({ ...prev, [documentId]: false }));
    }
  }, [loadingVersionsByDocument, versionsByDocument]);

  const handlePromote = async (documentId: string) => {
    const targetVersionId = (promoteTargets[documentId] || "").trim();
    if (!targetVersionId) {
      toast.error("Target version id is required.");
      return;
    }
    setActivePromoteId(documentId);
    try {
      await ingestionApi.promote(documentId, targetVersionId);
      toast.success("Document version promoted.");
      await loadDocuments();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to promote document version.");
    } finally {
      setActivePromoteId(null);
    }
  };

  const rows = useMemo(() => documents, [documents]);

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader
        heading="Document Promotion"
        subheading="Documents"
        description="Promote validated document versions using document id + target version id."
      >
        <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search by file name..."
            className="w-full sm:w-[260px]"
          />
          <Button
            variant="outline"
            onClick={loadDocuments}
            disabled={isLoading}
            className="gap-2"
          >
            <RefreshCw className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`} />
            Refresh
          </Button>
        </div>
      </PageHeader>

      <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)] shadow-none">
        <CardContent className="space-y-4 p-4 sm:p-6">
          {isLoading ? (
            <SkeletonTable rows={6} columns={6} />
          ) : rows.length === 0 ? (
            <EmptyState
              title="No documents found"
              description="Try changing your search term or refresh."
              icon={GitBranch}
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>File</TableHead>
                  <TableHead>Document ID</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Chunks</TableHead>
                  <TableHead>Target Version ID</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((doc) => (
                  <TableRow key={doc.id}>
                    <TableCell className="font-medium text-[var(--chat-text-primary)]">
                      {doc.file_name || "Untitled"}
                      <div className="text-xs text-[var(--chat-text-tertiary)] mt-1">
                        {(doc.file_type || "unknown").toUpperCase()}
                      </div>
                    </TableCell>
                    <TableCell className="font-mono text-xs text-[var(--chat-text-secondary)]">
                      {doc.id}
                    </TableCell>
                    <TableCell className="text-[var(--chat-text-secondary)]">
                      {doc.status || "unknown"}
                    </TableCell>
                    <TableCell className="text-[var(--chat-text-secondary)]">
                      {doc.chunk_count ?? "-"}
                    </TableCell>
                    <TableCell>
                      <div className="space-y-1">
                        <Label className="text-xs text-[var(--chat-text-tertiary)]">
                          Version id to activate
                        </Label>
                        <Select
                          value={promoteTargets[doc.id] || ""}
                          onValueChange={(value) =>
                            setPromoteTargets((prev) => ({ ...prev, [doc.id]: value }))
                          }
                          onOpenChange={(open) => {
                            if (open) {
                              loadVersions(doc.id);
                            }
                          }}
                        >
                          <SelectTrigger className="w-full font-mono text-xs">
                            <SelectValue
                              placeholder={
                                loadingVersionsByDocument[doc.id]
                                  ? "Loading versions..."
                                  : "Select target version"
                              }
                            />
                          </SelectTrigger>
                          <SelectContent>
                            {(versionsByDocument[doc.id] || []).map((version) => (
                              <SelectItem key={version.id} value={version.id}>
                                v{version.version_no} · {version.id.slice(0, 8)}
                                {version.is_active ? " · active" : ""}
                                {version.validation_passed ? " · validated" : ""}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </div>
                    </TableCell>
                    <TableCell className="text-right">
                      <Button
                        onClick={() => handlePromote(doc.id)}
                        disabled={activePromoteId === doc.id}
                        className="bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)]"
                      >
                        {activePromoteId === doc.id ? "Promoting..." : "Promote"}
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
