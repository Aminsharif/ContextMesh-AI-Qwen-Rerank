"use client";

import { useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Switch } from "@/components/ui/switch";
import { retrievalApi } from "@/lib/api";

type EvaluationReport = {
  summary?: {
    total_cases?: number;
    passed_cases?: number;
    failed_cases?: number;
    pass_rate?: number;
    avg_groundedness_score?: number;
    avg_citation_coverage_score?: number;
    passed_gate?: boolean;
  };
  cases?: Array<{ retrieval_log_id: string; passed: boolean; failure_reasons?: string[] }>;
};

export default function RetrievalEvaluationPage() {
  const [isLoading, setIsLoading] = useState(false);
  const [report, setReport] = useState<EvaluationReport | null>(null);
  const [form, setForm] = useState({
    tenant_id: "",
    limit: "200",
    min_groundedness_score: "0.35",
    min_citation_coverage_score: "1.0",
    min_pass_rate: "0.85",
    date_from: "",
    date_to: "",
    retrieval_log_ids: "",
    require_nonzero_retrieval: true,
  });

  const runEvaluation = async () => {
    setIsLoading(true);
    try {
      const payload = {
        tenant_id: form.tenant_id.trim() || undefined,
        limit: Number(form.limit),
        min_groundedness_score: Number(form.min_groundedness_score),
        min_citation_coverage_score: Number(form.min_citation_coverage_score),
        min_pass_rate: Number(form.min_pass_rate),
        date_from: form.date_from || undefined,
        date_to: form.date_to || undefined,
        retrieval_log_ids: form.retrieval_log_ids
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean),
        require_nonzero_retrieval: form.require_nonzero_retrieval,
      };
      const result = (await retrievalApi.runEvaluation(payload)) as EvaluationReport;
      setReport(result);
      toast.success("Retrieval evaluation completed.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to run retrieval evaluation.");
    } finally {
      setIsLoading(false);
    }
  };

  const summary = report?.summary;
  const failedCases = (report?.cases || []).filter((item) => !item.passed).slice(0, 5);

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader
        heading="Retrieval Evaluation"
        subheading="Phase 1"
        description="Run groundedness and citation coverage gate checks across retrieval logs."
      >
        <Button
          onClick={runEvaluation}
          disabled={isLoading}
          className="w-full sm:w-auto bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)]"
        >
          {isLoading ? "Running..." : "Run Evaluation"}
        </Button>
      </PageHeader>

      <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)]">
        <CardContent className="grid grid-cols-1 gap-4 p-4 sm:p-6 lg:grid-cols-2">
          <div className="space-y-2">
            <Label>Tenant ID (optional)</Label>
            <Input value={form.tenant_id} onChange={(e) => setForm((p) => ({ ...p, tenant_id: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Limit</Label>
            <Input type="number" value={form.limit} onChange={(e) => setForm((p) => ({ ...p, limit: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Min Groundedness</Label>
            <Input type="number" step="0.01" value={form.min_groundedness_score} onChange={(e) => setForm((p) => ({ ...p, min_groundedness_score: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Min Citation Coverage</Label>
            <Input type="number" step="0.01" value={form.min_citation_coverage_score} onChange={(e) => setForm((p) => ({ ...p, min_citation_coverage_score: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Min Pass Rate</Label>
            <Input type="number" step="0.01" value={form.min_pass_rate} onChange={(e) => setForm((p) => ({ ...p, min_pass_rate: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Require Nonzero Retrieval</Label>
            <div className="flex h-10 items-center">
              <Switch checked={form.require_nonzero_retrieval} onCheckedChange={(checked) => setForm((p) => ({ ...p, require_nonzero_retrieval: checked }))} />
            </div>
          </div>
          <div className="space-y-2">
            <Label>Date From (ISO)</Label>
            <Input placeholder="2026-04-01T00:00:00Z" value={form.date_from} onChange={(e) => setForm((p) => ({ ...p, date_from: e.target.value }))} />
          </div>
          <div className="space-y-2">
            <Label>Date To (ISO)</Label>
            <Input placeholder="2026-04-14T23:59:59Z" value={form.date_to} onChange={(e) => setForm((p) => ({ ...p, date_to: e.target.value }))} />
          </div>
          <div className="space-y-2 lg:col-span-2">
            <Label>Retrieval Log IDs (comma separated, optional)</Label>
            <Textarea value={form.retrieval_log_ids} onChange={(e) => setForm((p) => ({ ...p, retrieval_log_ids: e.target.value }))} placeholder="id-1,id-2,id-3" />
          </div>
        </CardContent>
      </Card>

      {summary ? (
        <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)]">
          <CardContent className="space-y-3 p-4 sm:p-6">
            <p className="text-sm font-medium">Evaluation Summary</p>
            <div className="grid grid-cols-2 gap-3 text-sm lg:grid-cols-4">
              <div>Total: {summary.total_cases ?? 0}</div>
              <div>Passed: {summary.passed_cases ?? 0}</div>
              <div>Failed: {summary.failed_cases ?? 0}</div>
              <div>Pass Rate: {summary.pass_rate ?? 0}</div>
              <div>Avg Groundedness: {summary.avg_groundedness_score ?? 0}</div>
              <div>Avg Citation: {summary.avg_citation_coverage_score ?? 0}</div>
              <div>Gate: {summary.passed_gate ? "Passed" : "Failed"}</div>
            </div>
            {failedCases.length > 0 ? (
              <div className="space-y-2">
                <p className="text-sm font-medium">Sample Failures</p>
                {failedCases.map((item) => (
                  <div key={item.retrieval_log_id} className="rounded-lg border border-[var(--chat-border)] px-3 py-2 text-xs">
                    <div className="font-mono">{item.retrieval_log_id}</div>
                    <div>{(item.failure_reasons || []).join(", ") || "unknown_failure"}</div>
                  </div>
                ))}
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
