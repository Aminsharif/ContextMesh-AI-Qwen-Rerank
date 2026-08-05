"use client";

import { useEffect, useMemo, useState } from "react";

import { Clock, Database, Files, Layers } from "lucide-react";
import { ingestionApi } from "@/lib/api";
import { formatBytes, formatTimestamp } from "@/lib/ingestion";
import { toast } from "sonner";

type StatsData = {
  total_files: number;
  total_chunks: number;
  storage_bytes: number;
  last_indexed_at?: string | null;
};

export function StatsCards() {
  const [statsData, setStatsData] = useState<StatsData | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    let active = true;
    setIsLoading(true);
    ingestionApi
      .stats()
      .then((data) => {
        if (!active) return;
        setStatsData(data as StatsData);
      })
      .catch((error) => {
        if (!active) return;
        toast.error(
          error instanceof Error ? error.message : "Failed to load document stats.",
        );
      })
      .finally(() => {
        if (!active) return;
        setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const stats = useMemo(() => {
    const totalFiles = statsData?.total_files ?? 0;
    const totalChunks = statsData?.total_chunks ?? 0;
    const storageBytes = statsData?.storage_bytes ?? 0;
    const lastIndexedAt = statsData?.last_indexed_at;
    return [
      {
        title: "Total Files",
        value: isLoading ? "—" : totalFiles.toLocaleString(),
        icon: Files,
      },
      {
        title: "Total Chunks",
        value: isLoading ? "—" : totalChunks.toLocaleString(),
        icon: Layers,
      },
      {
        title: "Storage Used",
        value: isLoading ? "—" : formatBytes(storageBytes),
        icon: Database,
      },
      {
        title: "Last Indexed",
        value: isLoading
          ? "—"
          : lastIndexedAt
            ? formatTimestamp(lastIndexedAt)
            : "—",
        icon: Clock,
      },
    ];
  }, [isLoading, statsData]);

  return (
    <div
      className="rounded-3xl p-8"
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
        boxShadow: "0 4px 30px -10px rgba(0, 0, 0, 0.15)",
      }}
    >
      <div className="grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
        {stats.map((stat) => (
          <div
            key={stat.title}
            className="group relative flex flex-col gap-5 rounded-2xl p-6 transition-all duration-300 hover:-translate-y-1"
            style={{
              backgroundColor: "var(--chat-main)",
              border: "1px solid var(--chat-border-strong)",
              boxShadow: "0 10px 15px -10px rgba(0, 0, 0, 0.05)"
            }}
          >
            <div
              className="flex size-12 items-center justify-center rounded-2xl bg-gradient-to-br from-[var(--chat-accent-soft)] to-transparent text-[var(--chat-accent)] shadow-inner transition-transform duration-300 group-hover:scale-110"
              style={{ border: "1px solid var(--chat-accent-soft)" }}
            >
              <stat.icon className="size-6 transition-all group-hover:drop-shadow-[0_0_8px_var(--chat-accent)]" />
            </div>
            <div className="space-y-1">
              <p className="text-3xl font-bold tracking-tight" style={{ color: "var(--chat-text-primary)" }}>
                {stat.value}
              </p>
              <p className="text-sm font-medium uppercase tracking-wider opacity-80" style={{ color: "var(--chat-text-tertiary)" }}>
                {stat.title}
              </p>
            </div>

            {/* Subtle glow effect on hover */}
            <div className="absolute inset-0 rounded-2xl bg-[var(--chat-accent)] opacity-0 transition-opacity duration-300 group-hover:opacity-[0.03]" />
          </div>
        ))}
      </div>
    </div>
  );
}
