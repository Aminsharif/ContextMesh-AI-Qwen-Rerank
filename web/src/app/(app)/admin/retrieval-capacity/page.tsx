"use client";

import { useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { retrievalApi } from "@/lib/api";

type CapacityPayload = {
  retrieval?: {
    queries?: number;
    latency_ms?: { p50?: number; p95?: number; p99?: number };
    degraded_count?: number;
    degraded_rate?: number;
    p95_budget_ms?: number;
  };
  ingestion?: {
    running_jobs?: number;
    pending_jobs?: number;
    deferred_jobs_today?: number;
  };
  alerts?: string[];
};

export default function RetrievalCapacityPage() {
  const [isLoading, setIsLoading] = useState(false);
  const [tenantId, setTenantId] = useState("");
  const [windowMinutes, setWindowMinutes] = useState("60");
  const [payload, setPayload] = useState<CapacityPayload | null>(null);

  const loadCapacity = async () => {
    setIsLoading(true);
    try {
      const result = (await retrievalApi.capacity({
        tenant_id: tenantId.trim() || undefined,
        window_minutes: Number(windowMinutes),
      })) as CapacityPayload;
      setPayload(result);
      toast.success("Capacity metrics loaded.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load capacity metrics.");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader
        heading="Retrieval Capacity"
        subheading="Phase 2"
        description="View retrieval latency, degraded rate, queue pressure, and alert signals."
      >
        <Button
          onClick={loadCapacity}
          disabled={isLoading}
          className="w-full sm:w-auto bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)]"
        >
          {isLoading ? "Loading..." : "Load Capacity"}
        </Button>
      </PageHeader>

      <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)]">
        <CardContent className="grid grid-cols-1 gap-4 p-4 sm:p-6 lg:grid-cols-2">
          <div className="space-y-2">
            <Label>Tenant ID (optional)</Label>
            <Input value={tenantId} onChange={(e) => setTenantId(e.target.value)} />
          </div>
          <div className="space-y-2">
            <Label>Window Minutes</Label>
            <Input type="number" value={windowMinutes} onChange={(e) => setWindowMinutes(e.target.value)} />
          </div>
        </CardContent>
      </Card>

      {payload ? (
        <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)]">
          <CardContent className="space-y-4 p-4 sm:p-6">
            <p className="text-sm font-medium">Capacity Summary</p>
            <div className="grid grid-cols-2 gap-3 text-sm lg:grid-cols-4">
              <div>Queries: {payload.retrieval?.queries ?? 0}</div>
              <div>P50: {payload.retrieval?.latency_ms?.p50 ?? 0} ms</div>
              <div>P95: {payload.retrieval?.latency_ms?.p95 ?? 0} ms</div>
              <div>P99: {payload.retrieval?.latency_ms?.p99 ?? 0} ms</div>
              <div>Degraded Count: {payload.retrieval?.degraded_count ?? 0}</div>
              <div>Degraded Rate: {payload.retrieval?.degraded_rate ?? 0}</div>
              <div>P95 Budget: {payload.retrieval?.p95_budget_ms ?? 0} ms</div>
              <div>Running Jobs: {payload.ingestion?.running_jobs ?? 0}</div>
              <div>Pending Jobs: {payload.ingestion?.pending_jobs ?? 0}</div>
              <div>Deferred Jobs Today: {payload.ingestion?.deferred_jobs_today ?? 0}</div>
            </div>
            <div className="space-y-2">
              <p className="text-sm font-medium">Alerts</p>
              {(payload.alerts || []).length === 0 ? (
                <p className="text-sm text-[var(--chat-text-tertiary)]">No active alerts.</p>
              ) : (
                (payload.alerts || []).map((alert) => (
                  <div key={alert} className="rounded-lg border border-[var(--chat-border)] px-3 py-2 text-xs">
                    {alert}
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
