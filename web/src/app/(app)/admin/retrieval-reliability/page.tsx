"use client";

import { useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { retrievalApi } from "@/lib/api";

type ReliabilityPayload = {
  status?: string;
  alerts?: string[];
  integrity?: {
    tenant_mismatch_count?: number;
    orphan_hit_count?: number;
  };
  slo?: {
    max_degraded_rate?: number;
    max_deferred_jobs_per_day?: number;
  };
};

export default function RetrievalReliabilityPage() {
  const [isLoading, setIsLoading] = useState(false);
  const [tenantId, setTenantId] = useState("");
  const [windowMinutes, setWindowMinutes] = useState("60");
  const [payload, setPayload] = useState<ReliabilityPayload | null>(null);

  const loadPosture = async () => {
    setIsLoading(true);
    try {
      const result = (await retrievalApi.reliabilityPosture({
        tenant_id: tenantId.trim() || undefined,
        window_minutes: Number(windowMinutes),
      })) as ReliabilityPayload;
      setPayload(result);
      toast.success("Reliability posture loaded.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load reliability posture.");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader
        heading="Reliability Posture"
        subheading="Phase 3"
        description="Check tenant integrity, SLO posture, and reliability alerts."
      >
        <Button
          onClick={loadPosture}
          disabled={isLoading}
          className="w-full sm:w-auto bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)]"
        >
          {isLoading ? "Loading..." : "Load Posture"}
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
            <p className="text-sm font-medium">Reliability Summary</p>
            <div className="grid grid-cols-2 gap-3 text-sm lg:grid-cols-4">
              <div>Status: {payload.status || "unknown"}</div>
              <div>Tenant Mismatch: {payload.integrity?.tenant_mismatch_count ?? 0}</div>
              <div>Orphan Hits: {payload.integrity?.orphan_hit_count ?? 0}</div>
              <div>Max Degraded Rate: {payload.slo?.max_degraded_rate ?? 0}</div>
              <div>Max Deferred/Day: {payload.slo?.max_deferred_jobs_per_day ?? 0}</div>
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
