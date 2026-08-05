"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Eye, Database, Search } from "lucide-react";
import { vectorStoresApi } from "@/lib/api";
import { toast } from "sonner";
import { PageHeader } from "@/components/ui/page-header";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/data-table";
import { SkeletonTable } from "@/components/ui/skeleton-table";
import { EmptyState } from "@/components/ui/empty-state";
import { VectorChunkModal } from "@/components/admin/vector-stores/VectorChunkModal";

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

type ProviderState = {
  provider: string;
  index_name: string;
  status: string;
  error?: string | null;
  chunk_count?: number;
};

const ALL_PROVIDERS = "all";

export default function VectorStoresPage() {
  const [chunks, setChunks] = useState<VectorChunk[]>([]);
  const [providers, setProviders] = useState<ProviderState[]>([]);
  const [provider, setProvider] = useState<string>(ALL_PROVIDERS);
  const [documentId] = useState("");
  const [userId] = useState("");
  const [fileName, setFileName] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [staging, setStaging] = useState("all");
  const [isLoading, setIsLoading] = useState(true);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [selectedChunk, setSelectedChunk] = useState<VectorChunk | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSearch(searchInput.trim());
    }, 300);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  useEffect(() => {
    setPage(1);
  }, [provider, documentId, userId, fileName, search, staging, pageSize]);

  const loadChunks = useCallback(async () => {
    setIsLoading(true);
    try {
      const payload = await vectorStoresApi.listChunks({
        provider: provider !== ALL_PROVIDERS ? provider : undefined,
        document_id: documentId.trim() || undefined,
        user_id: userId.trim() || undefined,
        file_name: fileName.trim() || undefined,
        search: search || undefined,
        staging: staging === "all" ? undefined : staging === "true" ? 1 : 0,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      });
      const items = Array.isArray(payload.data) ? payload.data : [];
      const meta = payload.meta as
        | { total?: number; providers?: ProviderState[] }
        | undefined;
      setChunks(items as VectorChunk[]);
      setProviders(Array.isArray(meta?.providers) ? meta.providers : []);
      setTotal(typeof meta?.total === "number" ? meta.total : items.length);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load vector chunks.");
    } finally {
      setIsLoading(false);
    }
  }, [provider, documentId, userId, fileName, search, staging, pageSize, page]);

  useEffect(() => {
    let isActive = true;
    const load = async () => {
      setIsLoading(true);
      try {
        const payload = await vectorStoresApi.listChunks({
          provider: provider !== ALL_PROVIDERS ? provider : undefined,
          document_id: documentId.trim() || undefined,
          user_id: userId.trim() || undefined,
          file_name: fileName.trim() || undefined,
          search: search || undefined,
          staging: staging === "all" ? undefined : staging === "true" ? 1 : 0,
          limit: pageSize,
          offset: (page - 1) * pageSize,
        });
        if (!isActive) return;
        const items = Array.isArray(payload.data) ? payload.data : [];
        const meta = payload.meta as
          | { total?: number; providers?: ProviderState[] }
          | undefined;
        setChunks(items as VectorChunk[]);
        setProviders(Array.isArray(meta?.providers) ? meta.providers : []);
        setTotal(typeof meta?.total === "number" ? meta.total : items.length);
      } catch (error) {
        if (!isActive) return;
        toast.error(error instanceof Error ? error.message : "Failed to load vector chunks.");
      } finally {
        if (isActive) {
          setIsLoading(false);
        }
      }
    };
    load();
    return () => {
      isActive = false;
    };
  }, [provider, documentId, userId, fileName, search, staging, pageSize, page]);

  const providerOptions = useMemo(() => {
    const source = providers.map((item) => item.provider).filter(Boolean);
    return Array.from(new Set(source));
  }, [providers]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const showingFrom = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const showingTo = total === 0 ? 0 : Math.min((page - 1) * pageSize + chunks.length, total);

  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages);
    }
  }, [page, totalPages]);

  const formatChunkText = (value?: string | null) => {
    const text = (value ?? "").trim();
    if (!text) return "—";
    if (text.length <= 150) return text;
    return `${text.slice(0, 150)}...`;
  };

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader 
        heading="Vector Database Chunks" 
        subheading="Vector Stores"
        description="Browse chunked vectors across every configured provider."
      />

      <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)] shadow-none">
        <CardContent className="space-y-4 p-4 sm:p-6">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-6">
            <div className="xl:col-span-1">
              <Select value={provider} onValueChange={setProvider}>
                <SelectTrigger className="w-full bg-[var(--chat-surface-hover)] border-[var(--chat-border)]">
                  <SelectValue placeholder="Provider" />
                </SelectTrigger>
                <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)]">
                  <SelectItem value={ALL_PROVIDERS}>All providers</SelectItem>
                  {providerOptions.map((option) => (
                    <SelectItem key={option} value={option}>
                      {option}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="xl:col-span-1">
              <Select value={staging} onValueChange={setStaging}>
                <SelectTrigger className="w-full bg-[var(--chat-surface-hover)] border-[var(--chat-border)]">
                  <SelectValue placeholder="Staging" />
                </SelectTrigger>
                <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)]">
                  <SelectItem value="all">All stages</SelectItem>
                  <SelectItem value="true">Staging</SelectItem>
                  <SelectItem value="false">Production</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="relative xl:col-span-1">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[var(--chat-text-tertiary)]" />
                <Input
                    placeholder="File name"
                    value={fileName}
                    onChange={(event) => setFileName(event.target.value)}
                    className="w-full pl-9 bg-[var(--chat-surface-hover)] border-transparent focus-visible:ring-1 focus-visible:ring-[var(--chat-accent)] transition-all"
                />
            </div>
            <div className="relative xl:col-span-3">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[var(--chat-text-tertiary)]" />
                <Input
                    placeholder="Search chunk text or metadata"
                    value={searchInput}
                    onChange={(event) => setSearchInput(event.target.value)}
                    className="w-full pl-9 bg-[var(--chat-surface-hover)] border-transparent focus-visible:ring-1 focus-visible:ring-[var(--chat-accent)] transition-all"
                />
            </div>
          </div>

          {providers.length > 0 && (
            <div className="flex max-w-full gap-2 overflow-x-auto pb-1 mt-2">
                {providers.map((state) => (
                <Badge
                    key={`${state.provider}-${state.index_name}`}
                    variant={state.status === "ok" ? "secondary" : "outline"}
                    title={state.error || ""}
                    className={`shrink-0 ${state.status === "ok" ? "bg-emerald-500/10 text-emerald-500 border-emerald-500/20" : ""}`}
                >
                    {state.provider} · {state.index_name} · {state.status}
                </Badge>
                ))}
            </div>
          )}

          {isLoading ? (
             <SkeletonTable rows={10} columns={5} />
          ) : chunks.length === 0 ? (
             <EmptyState
                title="No vectors found"
                description="There are no chunks matching your search filters in the vector database."
                icon={Database}
             />
          ) : (
             <Table>
                <TableHeader>
                    <TableRow>
                        <TableHead>Provider / Index</TableHead>
                        <TableHead>File</TableHead>
                        <TableHead>Chunk Text</TableHead>
                        <TableHead className="text-right">Action</TableHead>
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {chunks.reduce<Array<typeof chunks[0]>>((acc, chunk) => {
                      const key = `${chunk.provider}-${chunk.id}`;
                      if (!acc.some((c) => `${c.provider}-${c.id}` === key)) {
                        acc.push(chunk);
                      }
                      return acc;
                    }, []).map((chunk) => (
                        <TableRow key={`${chunk.provider}-${chunk.id}`}>
                            <TableCell className="font-medium text-[var(--chat-text-primary)]">
                                {chunk.provider || "—"}
                                <div className="text-xs text-[var(--chat-text-tertiary)] font-normal mt-1">{chunk.index_name || "—"}</div>
                            </TableCell>
                            <TableCell className="text-[var(--chat-text-secondary)]">
                                {chunk.file_name || "—"}
                            </TableCell>
                            <TableCell className="text-[var(--chat-text-tertiary)] max-w-[400px]">
                                <div className="truncate w-full" title={chunk.chunk_text || ""}>
                                    {formatChunkText(chunk.chunk_text)}
                                </div>
                            </TableCell>
                            <TableCell className="text-right">
                                <Button
                                    type="button"
                                    variant="ghost"
                                    size="icon"
                                    onClick={() => setSelectedChunk(chunk)}
                                    aria-label="View chunk details"
                                    className="h-8 w-8 text-[var(--chat-text-secondary)] hover:text-[var(--chat-text-primary)] hover:bg-[var(--chat-surface-hover)]"
                                >
                                    <Eye className="size-4" />
                                </Button>
                            </TableCell>
                        </TableRow>
                    ))}
                </TableBody>
            </Table>
          )}

          {total > 0 && (
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between border-t border-[var(--chat-border)] pt-4 mt-4">
                <div className="text-sm text-[var(--chat-text-tertiary)]">
                    Showing <span className="font-medium text-[var(--chat-text-secondary)]">{showingFrom}</span> to <span className="font-medium text-[var(--chat-text-secondary)]">{showingTo}</span> of <span className="font-medium text-[var(--chat-text-secondary)]">{total}</span> chunks
                </div>
                
                <div className="flex items-center gap-4">
                    <div className="flex items-center gap-2">
                        <Label className="text-xs text-[var(--chat-text-tertiary)]">Rows</Label>
                        <select
                            className="h-8 rounded-md border border-[var(--chat-border)] bg-[var(--chat-surface-hover)] px-2 text-xs text-[var(--chat-text-primary)] outline-none focus:ring-1 focus:ring-[var(--chat-accent)] transition-all cursor-pointer"
                            value={pageSize}
                            onChange={(e) => setPageSize(Number(e.target.value))}
                        >
                            <option value={10}>10</option>
                            <option value={20}>20</option>
                            <option value={50}>50</option>
                        </select>
                    </div>

                    <div className="flex items-center gap-2">
                        <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            className="h-8 w-8 p-0 lg:w-auto lg:px-3 text-xs border-[var(--chat-border-strong)] bg-transparent hover:bg-[var(--chat-surface-hover)] disabled:opacity-50"
                            disabled={page <= 1}
                            onClick={() => setPage((current) => Math.max(1, current - 1))}
                        >
                            <span className="sr-only lg:not-sr-only">Previous</span>
                            <span className="lg:sr-only">&larr;</span>
                        </Button>
                        <div className="text-xs font-medium text-[var(--chat-text-secondary)] min-w-[3rem] text-center">
                            {page} / {totalPages}
                        </div>
                        <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            className="h-8 w-8 p-0 lg:w-auto lg:px-3 text-xs border-[var(--chat-border-strong)] bg-transparent hover:bg-[var(--chat-surface-hover)] disabled:opacity-50"
                            disabled={page >= totalPages}
                            onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                        >
                            <span className="sr-only lg:not-sr-only">Next</span>
                            <span className="lg:sr-only">&rarr;</span>
                        </Button>
                    </div>
                </div>
                {/* Refresh is just an extra button */}
                <div className="flex">
                    <Button variant="ghost" size="sm" onClick={loadChunks} disabled={isLoading}>
                      Refresh
                    </Button>
                </div>
            </div>
          )}
        </CardContent>
      </Card>

      <VectorChunkModal
        chunk={selectedChunk}
        onOpenChange={(open) => {
            if (!open) setSelectedChunk(null);
        }}
      />
    </div>
  );
}
