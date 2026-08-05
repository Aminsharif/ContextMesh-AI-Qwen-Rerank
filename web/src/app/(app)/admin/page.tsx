"use client";

import { useEffect, useMemo, useState } from "react";
import { ActivityFeed } from "@/components/admin/ActivityFeed";
import { StatCard } from "@/components/admin/StatCard";
import { UsageChart } from "@/components/admin/UsageChart";
import { BarChart3, Database, MessageSquare, Users } from "lucide-react";
import { llmUsageApi } from "@/lib/api";
import { toast } from "sonner";

type ChartPoint = { name: string; value: number };
type ActivityItem = { id: string; type: string; message: string; created_at?: string | null };

type DashboardUsage = {
  summary: {
    total_users: number;
    total_tokens: number;
    total_vectors: number;
    api_calls_today: number;
  };
  charts: {
    api_usage: ChartPoint[];
    token_usage: ChartPoint[];
  };
  recent_activity?: ActivityItem[];
};

export default function AdminDashboardPage() {
  const [dashboard, setDashboard] = useState<DashboardUsage | null>(null);

  useEffect(() => {
    let isActive = true;
    const load = async () => {
      try {
        const data = (await llmUsageApi.dashboard({ window_days: 7 })) as DashboardUsage;
        if (!isActive) return;
        setDashboard(data);
      } catch (error) {
        if (!isActive) return;
        toast.error(error instanceof Error ? error.message : "Failed to load dashboard data.");
      }
    };
    load();
    return () => { isActive = false; };
  }, []);

  const numberFormatter = useMemo(() => new Intl.NumberFormat("en-US"), []);
  const summary = dashboard?.summary;
  const apiUsage = dashboard?.charts.api_usage ?? [];
  const tokenUsage = dashboard?.charts.token_usage ?? [];
  const recentActivity = dashboard?.recent_activity ?? [];

  const stats = [
    { title: "Total Users", value: numberFormatter.format(summary?.total_users ?? 0), trend: "All users", icon: Users },
    { title: "Total Tokens", value: numberFormatter.format(summary?.total_tokens ?? 0), trend: "All-time usage", icon: MessageSquare },
    { title: "Total Vectors", value: numberFormatter.format(summary?.total_vectors ?? 0), trend: "Indexed chunks", icon: Database },
    { title: "API Calls Today", value: numberFormatter.format(summary?.api_calls_today ?? 0), trend: "Today", icon: BarChart3 },
  ];

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="space-y-1">
        <p className="text-xs font-medium uppercase tracking-wider" style={{ color: "var(--chat-accent)" }}>
          Admin Dashboard
        </p>
        <h1 className="text-2xl font-semibold" style={{ color: "var(--chat-text-primary)" }}>
          AI Platform Overview
        </h1>
        <p className="text-sm" style={{ color: "var(--chat-text-tertiary)" }}>
          Monitor users, providers, vector stores, and global usage trends.
        </p>
      </div>

      {/* Stats grid */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {stats.map((stat) => (
          <StatCard key={stat.title} {...stat} />
        ))}
      </div>

      {/* Charts + activity */}
      <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
        <div className="grid gap-6">
          <UsageChart title="API Usage (Last 7 Days)" data={apiUsage} />
          <UsageChart title="Tokens Consumed" data={tokenUsage} color="#10b981" />
        </div>
        <ActivityFeed activities={recentActivity} isLoading={!dashboard} />
      </div>

      {/* System status */}
      <div
        className="flex items-center justify-between rounded-xl px-5 py-4"
        style={{
          backgroundColor: "var(--chat-surface)",
          border: "1px solid var(--chat-border)",
        }}
      >
        <div>
          <p className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>
            System Status
          </p>
          <p className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
            All ingestion jobs are running smoothly.
          </p>
        </div>
        <div className="flex items-center gap-2 text-sm font-medium text-emerald-500">
          <span className="size-2 rounded-full bg-emerald-500" />
          Healthy
        </div>
      </div>
    </div>
  );
}
