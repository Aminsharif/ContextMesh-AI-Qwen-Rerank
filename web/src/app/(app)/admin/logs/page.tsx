"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PageHeader } from "@/components/ui/page-header";
import { retrievalApi } from "@/lib/api";

type RetrievalLog = {
  id: string;
  tenant_id?: string | null;
  user_id?: string | null;
  thread_id?: string | null;
  run_id?: string | null;
  request_id?: string | null;
  query_text?: string | null;
  rewritten_query_text?: string | null;
  vector_hit_count?: number | null;
  bm25_hit_count?: number | null;
  parent_hit_count?: number | null;
  retrieved_count?: number | null;
  retrieval_latency_ms?: number | null;
  created_at?: string | null;
};

function formatTimestamp(value?: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString();
}

function formatCount(value?: number | null): string {
  return typeof value === "number" ? String(value) : "—";
}

export default function LogsPage() {
  const [logs, setLogs] = useState<RetrievalLog[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [requestId, setRequestId] = useState("");
  const [threadId, setThreadId] = useState("");
  const [isLoading, setIsLoading] = useState(false);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  const loadLogs = useCallback(async () => {
    setIsLoading(true);
    try {
      const payload = await retrievalApi.logs({
        limit: pageSize,
        offset: (page - 1) * pageSize,
        date_from: dateFrom ? `${dateFrom}T00:00:00` : undefined,
        date_to: dateTo ? `${dateTo}T23:59:59` : undefined,
        request_id: requestId.trim() || undefined,
        thread_id: threadId.trim() || undefined,
      });
      const items = Array.isArray(payload.data)
        ? (payload.data as RetrievalLog[])
        : [];
      const meta = payload.meta as { total?: number } | undefined;
      setLogs(items);
      setTotal(typeof meta?.total === "number" ? meta.total : items.length);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to load retrieval logs.",
      );
      setLogs([]);
      setTotal(0);
    } finally {
      setIsLoading(false);
    }
  }, [page, pageSize, dateFrom, dateTo, requestId, threadId]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  useEffect(() => {
    setPage(1);
  }, [pageSize, dateFrom, dateTo, requestId, threadId]);

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader
        heading="Retrieval Logs"
        subheading="Observability"
        description="Per-query retrieval audit trail: rewritten query, hit counts per retriever, and latency. Admin accounts see all tenants' logs; regular users see their own."
      >
        <Button
          variant="outline"
          size="sm"
          onClick={() => void loadLogs()}
          disabled={isLoading}
          className="gap-2"
        >
          <RefreshCw className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`} />
          Refresh
        </Button>
      </PageHeader>

      <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)] shadow-none">
        <CardContent className="space-y-6 p-4 sm:p-6">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-5">
            <div className="space-y-2">
              <Label htmlFor="date-from" className="text-xs text-[var(--chat-text-tertiary)]">
                From
              </Label>
              <Input
                id="date-from"
                type="date"
                value={dateFrom}
                onChange={(event) => setDateFrom(event.target.value)}
                className="bg-[var(--chat-surface-hover)] border-transparent focus-visible:ring-1 focus-visible:ring-[var(--chat-accent)]"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="date-to" className="text-xs text-[var(--chat-text-tertiary)]">
                To
              </Label>
              <Input
                id="date-to"
                type="date"
                value={dateTo}
                onChange={(event) => setDateTo(event.target.value)}
                className="bg-[var(--chat-surface-hover)] border-transparent focus-visible:ring-1 focus-visible:ring-[var(--chat-accent)]"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="request-id" className="text-xs text-[var(--chat-text-tertiary)]">
                Request ID
              </Label>
              <Input
                id="request-id"
                placeholder="Exact match"
                value={requestId}
                onChange={(event) => setRequestId(event.target.value)}
                className="bg-[var(--chat-surface-hover)] border-transparent focus-visible:ring-1 focus-visible:ring-[var(--chat-accent)]"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="thread-id" className="text-xs text-[var(--chat-text-tertiary)]">
                Thread ID
              </Label>
              <Input
                id="thread-id"
                placeholder="Exact match"
                value={threadId}
                onChange={(event) => setThreadId(event.target.value)}
                className="bg-[var(--chat-surface-hover)] border-transparent focus-visible:ring-1 focus-visible:ring-[var(--chat-accent)]"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="page-size" className="text-xs text-[var(--chat-text-tertiary)]">
                Rows per page
              </Label>
              <select
                id="page-size"
                value={pageSize}
                onChange={(event) => setPageSize(Number(event.target.value))}
                className="h-9 w-full rounded-md border border-transparent bg-[var(--chat-surface-hover)] px-3 text-sm text-[var(--chat-text-primary)] outline-none focus:ring-1 focus:ring-[var(--chat-accent)]"
              >
                <option value={10}>10</option>
                <option value={25}>25</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] border-collapse text-sm">
              <thead>
                <tr className="border-b border-[var(--chat-border)] text-left text-xs uppercase tracking-wide text-[var(--chat-text-tertiary)]">
                  <th className="px-3 py-2 font-medium">Timestamp</th>
                  <th className="px-3 py-2 font-medium">Query</th>
                  <th className="px-3 py-2 font-medium">User</th>
                  <th className="px-3 py-2 font-medium">Request</th>
                  <th className="px-3 py-2 text-right font-medium">Vector</th>
                  <th className="px-3 py-2 text-right font-medium">BM25</th>
                  <th className="px-3 py-2 text-right font-medium">Parent</th>
                  <th className="px-3 py-2 text-right font-medium">Retrieved</th>
                  <th className="px-3 py-2 text-right font-medium">Latency</th>
                </tr>
              </thead>
              <tbody>
                {isLoading && logs.length === 0 && (
                  <tr>
                    <td colSpan={9} className="px-3 py-8 text-center text-[var(--chat-text-tertiary)]">
                      Loading retrieval logs…
                    </td>
                  </tr>
                )}
                {!isLoading && logs.length === 0 && (
                  <tr>
                    <td colSpan={9} className="px-3 py-8 text-center text-[var(--chat-text-tertiary)]">
                      No retrieval logs found for the selected filters.
                    </td>
                  </tr>
                )}
                {logs.map((log) => (
                  <tr
                    key={log.id}
                    className="border-b border-[var(--chat-border)] align-top transition-colors hover:bg-[var(--chat-surface-hover)]"
                  >
                    <td className="whitespace-nowrap px-3 py-3 text-[var(--chat-text-secondary)]">
                      {formatTimestamp(log.created_at)}
                    </td>
                    <td className="max-w-[340px] px-3 py-3">
                      <div className="truncate text-[var(--chat-text-primary)]" title={log.query_text ?? ""}>
                        {log.query_text || "—"}
                      </div>
                      {log.rewritten_query_text && log.rewritten_query_text !== log.query_text && (
                        <div
                          className="mt-1 truncate text-xs text-[var(--chat-text-tertiary)]"
                          title={log.rewritten_query_text}
                        >
                          rewritten: {log.rewritten_query_text}
                        </div>
                      )}
                    </td>
                    <td className="max-w-[160px] truncate px-3 py-3 font-mono text-xs text-[var(--chat-text-tertiary)]" title={log.user_id ?? ""}>
                      {log.user_id || "—"}
                    </td>
                    <td className="max-w-[160px] truncate px-3 py-3 font-mono text-xs text-[var(--chat-text-tertiary)]" title={log.request_id ?? log.run_id ?? ""}>
                      {log.request_id || log.run_id || "—"}
                    </td>
                    <td className="px-3 py-3 text-right text-[var(--chat-text-secondary)]">
                      {formatCount(log.vector_hit_count)}
                    </td>
                    <td className="px-3 py-3 text-right text-[var(--chat-text-secondary)]">
                      {formatCount(log.bm25_hit_count)}
                    </td>
                    <td className="px-3 py-3 text-right text-[var(--chat-text-secondary)]">
                      {formatCount(log.parent_hit_count)}
                    </td>
                    <td className="px-3 py-3 text-right font-medium text-[var(--chat-text-primary)]">
                      {formatCount(log.retrieved_count)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-right text-[var(--chat-text-secondary)]">
                      {typeof log.retrieval_latency_ms === "number"
                        ? `${Math.round(log.retrieval_latency_ms)} ms`
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {total > 0 && (
            <div className="flex flex-col gap-4 border-t border-[var(--chat-border)] pt-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="text-sm text-[var(--chat-text-tertiary)]">
                Showing{" "}
                <span className="font-medium text-[var(--chat-text-secondary)]">
                  {Math.min(total, (page - 1) * pageSize + 1)}
                </span>{" "}
                to{" "}
                <span className="font-medium text-[var(--chat-text-secondary)]">
                  {Math.min(total, page * pageSize)}
                </span>{" "}
                of{" "}
                <span className="font-medium text-[var(--chat-text-secondary)]">{total}</span>{" "}
                logs
              </div>

              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="h-8 border-[var(--chat-border-strong)] bg-transparent text-xs hover:bg-[var(--chat-surface-hover)] disabled:opacity-50"
                  disabled={page <= 1}
                  onClick={() => setPage((current) => Math.max(1, current - 1))}
                >
                  Previous
                </Button>
                <div className="min-w-[3rem] text-center text-xs font-medium text-[var(--chat-text-secondary)]">
                  {page} / {totalPages}
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="h-8 border-[var(--chat-border-strong)] bg-transparent text-xs hover:bg-[var(--chat-surface-hover)] disabled:opacity-50"
                  disabled={page >= totalPages}
                  onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                >
                  Next
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
