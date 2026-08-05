"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { BarChart3, Coins, MessageSquare, Users } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PageHeader } from "@/components/ui/page-header";
import { StatCard } from "@/components/admin/StatCard";
import { UsageChart } from "@/components/admin/UsageChart";
import { llmUsageApi } from "@/lib/api";
import { toast } from "sonner";

type ChartPoint = { name: string; value: number };

type UsageAnalytics = {
  summary: {
    total_requests: number;
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    total_cost: number;
    embedding_tokens: number;
    chat_tokens: number;
  };
  charts: {
    daily_total_tokens: ChartPoint[];
    daily_embedding_tokens: ChartPoint[];
    daily_chat_tokens: ChartPoint[];
  };
  breakdown: {
    request_types: {
      request_type: string;
      requests: number;
      tokens: number;
      cost: number;
    }[];
    top_users: {
      user_id: string;
      name: string;
      requests: number;
      tokens: number;
      cost: number;
    }[];
  };
};

export default function UsagePage() {
  const [windowDays, setWindowDays] = useState("7");
  const [isLoading, setIsLoading] = useState(false);
  const [analytics, setAnalytics] = useState<UsageAnalytics | null>(null);

  const fetchUsageAnalytics = useCallback(async () => {
    setIsLoading(true);
    try {
      const result = (await llmUsageApi.analytics({
        window_days: Number(windowDays),
      })) as UsageAnalytics;
      setAnalytics(result);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to load usage analytics.",
      );
    } finally {
      setIsLoading(false);
    }
  }, [windowDays]);

  useEffect(() => {
    let isActive = true;
    const load = async () => {
      setIsLoading(true);
      try {
        const result = (await llmUsageApi.analytics({
          window_days: Number(windowDays),
        })) as UsageAnalytics;
        if (!isActive) return;
        setAnalytics(result);
      } catch (error) {
        if (!isActive) return;
        toast.error(
          error instanceof Error ? error.message : "Failed to load usage analytics.",
        );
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
  }, [windowDays]);

  const numberFormatter = useMemo(() => new Intl.NumberFormat("en-US"), []);
  const currencyFormatter = useMemo(
    () =>
      new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: "USD",
        minimumFractionDigits: 4,
        maximumFractionDigits: 4,
      }),
    [],
  );

  const summary = analytics?.summary;
  const charts = analytics?.charts;
  const requestTypeRows = analytics?.breakdown.request_types ?? [];
  const topUsers = analytics?.breakdown.top_users ?? [];

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader 
        heading="Usage Analytics" 
        subheading="Usage & Billing"
        description="Track token, embedding, and chat consumption across customers."
      >
        <div className="flex w-full flex-wrap items-center gap-2 md:w-auto md:flex-nowrap">
          <Select value={windowDays} onValueChange={setWindowDays}>
            <SelectTrigger className="w-[140px] bg-[var(--chat-surface-hover)] border-[var(--chat-border)]">
              <SelectValue placeholder="Window" />
            </SelectTrigger>
            <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
              <SelectItem value="7">Last 7 days</SelectItem>
              <SelectItem value="14">Last 14 days</SelectItem>
              <SelectItem value="30">Last 30 days</SelectItem>
            </SelectContent>
          </Select>
          <Button
            variant="outline"
            onClick={fetchUsageAnalytics}
            disabled={isLoading}
            className="w-full sm:w-auto bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)] border-none"
          >
            {isLoading ? "Loading..." : "Refresh"}
          </Button>
        </div>
      </PageHeader>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          title="Total Requests"
          value={numberFormatter.format(summary?.total_requests ?? 0)}
          trend={`Last ${windowDays} days`}
          icon={BarChart3}
        />
        <StatCard
          title="Total Tokens"
          value={numberFormatter.format(summary?.total_tokens ?? 0)}
          trend={`Prompt ${numberFormatter.format(summary?.prompt_tokens ?? 0)} • Completion ${numberFormatter.format(summary?.completion_tokens ?? 0)}`}
          icon={MessageSquare}
        />
        <StatCard
          title="Embedding Tokens"
          value={numberFormatter.format(summary?.embedding_tokens ?? 0)}
          trend={`Chat ${numberFormatter.format(summary?.chat_tokens ?? 0)}`}
          icon={Users}
        />
        <StatCard
          title="Estimated Cost"
          value={currencyFormatter.format(summary?.total_cost ?? 0)}
          trend={`Last ${windowDays} days`}
          icon={Coins}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <UsageChart
          title={`Total Tokens (${windowDays} Days)`}
          data={charts?.daily_total_tokens ?? []}
        />
        <UsageChart
          title="Embedding Usage"
          data={charts?.daily_embedding_tokens ?? []}
          color="#f97316"
        />
        <UsageChart title="Chat Usage" data={charts?.daily_chat_tokens ?? []} color="#8b5cf6" />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="rounded-2xl" style={{ backgroundColor: "var(--chat-surface)", border: "1px solid var(--chat-border)" }}>
          <CardContent className="space-y-4">
            <div>
              <p className="text-sm font-medium">Request Type Breakdown</p>
              <p className="text-xs text-[var(--chat-text-tertiary)]">
                Usage distribution by request type.
              </p>
            </div>
            <div className="space-y-2">
              {requestTypeRows.length === 0 ? (
                <p className="text-sm text-[var(--chat-text-tertiary)]">No usage data available.</p>
              ) : (
                requestTypeRows.map((item) => (
                  <div
                    key={item.request_type}
                    className="flex flex-col gap-1 rounded-lg border border-[var(--chat-border)] px-3 py-2 text-sm sm:flex-row sm:items-center sm:justify-between"
                  >
                    <span className="font-medium">{item.request_type}</span>
                    <span className="text-muted-foreground">
                      {numberFormatter.format(item.tokens)} tokens •{" "}
                      {numberFormatter.format(item.requests)} requests
                    </span>
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>
        <Card className="rounded-2xl" style={{ backgroundColor: "var(--chat-surface)", border: "1px solid var(--chat-border)" }}>
          <CardContent className="space-y-4">
            <div>
              <p className="text-sm font-medium">Top Users by Token Usage</p>
              <p className="text-xs text-[var(--chat-text-tertiary)]">
                Highest token consumers in selected window.
              </p>
            </div>
            <div className="space-y-2">
              {topUsers.length === 0 ? (
                <p className="text-sm text-[var(--chat-text-tertiary)]">No usage data available.</p>
              ) : (
                topUsers.map((item) => (
                  <div
                    key={item.user_id}
                    className="flex flex-col gap-1 rounded-lg border border-[var(--chat-border)] px-3 py-2 text-sm sm:flex-row sm:items-center sm:justify-between"
                  >
                    <span className="font-medium">{item.name || item.user_id}</span>
                    <span className="text-muted-foreground">
                      {numberFormatter.format(item.tokens)} tokens •{" "}
                      {currencyFormatter.format(item.cost)}
                    </span>
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
