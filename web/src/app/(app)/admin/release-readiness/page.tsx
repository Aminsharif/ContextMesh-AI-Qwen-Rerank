"use client";

import { useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { retrievalApi } from "@/lib/api";

type ReadinessReport = {
  status?: string;
  release_ready?: boolean;
  blockers?: string[];
  checklist?: Record<string, boolean>;
  evidence?: {
    snapshot?: Record<string, unknown>;
  };
};

export default function ReleaseReadinessPage() {
  const [isLoading, setIsLoading] = useState(false);
  const [report, setReport] = useState<ReadinessReport | null>(null);
  const [form, setForm] = useState({
    tenant_id: "",
    window_minutes: "1440",
    evaluation_limit: "300",
    min_groundedness_score: "",
    min_citation_coverage_score: "",
    min_pass_rate: "",
  });

  const runReadiness = async () => {
    setIsLoading(true);
    try {
      const payload = {
        tenant_id: form.tenant_id.trim() || undefined,
        window_minutes: Number(form.window_minutes),
        evaluation_limit: Number(form.evaluation_limit),
        min_groundedness_score: form.min_groundedness_score ? Number(form.min_groundedness_score) : undefined,
        min_citation_coverage_score: form.min_citation_coverage_score ? Number(form.min_citation_coverage_score) : undefined,
        min_pass_rate: form.min_pass_rate ? Number(form.min_pass_rate) : undefined,
      };
      const result = (await retrievalApi.releaseReadiness(payload)) as ReadinessReport;
      setReport(result);
      toast.success("Release readiness report generated.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to generate release readiness report.");
    } finally {
      setIsLoading(false);
    }
  };

  const blockers = report?.blockers || [];
  const checklist = report?.checklist || {};

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader
        heading="Release Readiness"
        subheading="Phase 4"
        description="Run the go/no-go release gate across quality, latency, reliability, and security."
      >
        <Button
          onClick={runReadiness}
          disabled={isLoading}
          className="w-full sm:w-auto bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)]"
        >
          {isLoading ? "Running..." : "Generate Report"}
        </Button>
      </PageHeader>

      <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)]">
        <CardContent className="grid grid-cols-1 gap-4 p-4 sm:p-6 lg:grid-cols-2">
          <div className="space-y-2">
            <Label>Tenant ID (optional)</Label>
            <Input value={form.tenant_id} onChange={(e) => setForm((p) => ({ ...p, tenant_id: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Window Minutes</Label>
            <Input type="number" value={form.window_minutes} onChange={(e) => setForm((p) => ({ ...p, window_minutes: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Evaluation Limit</Label>
            <Input type="number" value={form.evaluation_limit} onChange={(e) => setForm((p) => ({ ...p, evaluation_limit: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Min Groundedness (optional)</Label>
            <Input type="number" step="0.01" value={form.min_groundedness_score} onChange={(e) => setForm((p) => ({ ...p, min_groundedness_score: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Min Citation Coverage (optional)</Label>
            <Input type="number" step="0.01" value={form.min_citation_coverage_score} onChange={(e) => setForm((p) => ({ ...p, min_citation_coverage_score: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Min Pass Rate (optional)</Label>
            <Input type="number" step="0.01" value={form.min_pass_rate} onChange={(e) => setForm((p) => ({ ...p, min_pass_rate: e.target.value }))} />
          </div>
        </CardContent>
      </Card>

      {report ? (
        <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)]">
          <CardContent className="space-y-4 p-4 sm:p-6">
            <p className="text-sm font-medium">Release Decision</p>
            <div className="grid grid-cols-2 gap-3 text-sm lg:grid-cols-4">
              <div>Status: {report.status || "unknown"}</div>
              <div>Release Ready: {report.release_ready ? "Yes" : "No"}</div>
              <div>Blocker Count: {blockers.length}</div>
            </div>

            <div className="space-y-2">
              <p className="text-sm font-medium">Blockers</p>
              {blockers.length === 0 ? (
                <p className="text-sm text-[var(--chat-text-tertiary)]">No blockers.</p>
              ) : (
                blockers.map((blocker) => (
                  <div key={blocker} className="rounded-lg border border-[var(--chat-border)] px-3 py-2 text-xs">
                    {blocker}
                  </div>
                ))
              )}
            </div>

            <div className="space-y-2">
              <p className="text-sm font-medium">Checklist</p>
              {Object.keys(checklist).length === 0 ? (
                <p className="text-sm text-[var(--chat-text-tertiary)]">Checklist not available.</p>
              ) : (
                Object.entries(checklist).map(([key, value]) => (
                  <div key={key} className="rounded-lg border border-[var(--chat-border)] px-3 py-2 text-xs">
                    {key}: {value ? "pass" : "fail"}
                  </div>
                ))
              )}
            </div>

            {report.evidence?.snapshot ? (
              <div className="space-y-2">
                <p className="text-sm font-medium">Snapshot</p>
                <pre className="overflow-auto rounded-lg border border-[var(--chat-border)] bg-[var(--chat-surface-hover)] p-3 text-xs">
                  {JSON.stringify(report.evidence.snapshot, null, 2)}
                </pre>
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
