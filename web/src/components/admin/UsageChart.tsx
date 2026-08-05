"use client";

import { useMemo } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export function UsageChart({
  title,
  data,
  color = "#00a8a8",
}: {
  title: string;
  data: { name: string; value: number }[];
  color?: string;
}) {
  const chartData = useMemo(
    () =>
      data.map((item) => ({
        name: String(item.name ?? ""),
        value: Number(item.value ?? 0),
      })),
    [data],
  );

  const axisFormatter = useMemo(
    () =>
      new Intl.NumberFormat("en-US", {
        notation: "compact",
        maximumFractionDigits: 1,
      }),
    [],
  );

  const tooltipFormatter = useMemo(() => new Intl.NumberFormat("en-US"), []);

  return (
    <div
      className="rounded-xl p-5"
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
      }}
    >
      <div className="mb-4">
        <p className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>
          {title}
        </p>
        <p className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
          Activity insights across the last 7 days.
        </p>
      </div>
      <div className="h-60">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--chat-border)" />
            <XAxis
              dataKey="name"
              tickLine={false}
              axisLine={false}
              minTickGap={20}
              tick={{ fill: "var(--chat-text-tertiary)", fontSize: 12 }}
            />
            <YAxis
              tickLine={false}
              axisLine={false}
              width={56}
              tick={{ fill: "var(--chat-text-tertiary)", fontSize: 12 }}
              tickFormatter={(value) => axisFormatter.format(Number(value || 0))}
            />
            <Tooltip
              cursor={{ stroke: "var(--chat-border-strong)" }}
              formatter={(value) => tooltipFormatter.format(Number(value || 0))}
              contentStyle={{
                borderRadius: 10,
                backgroundColor: "var(--chat-surface-hover)",
                borderColor: "var(--chat-border-strong)",
                color: "var(--chat-text-primary)",
                boxShadow: "0 8px 24px rgba(0,0,0,0.3)",
              }}
              labelStyle={{ color: "var(--chat-text-secondary)" }}
            />
            <Line
              type="monotone"
              dataKey="value"
              stroke={color}
              strokeWidth={2.5}
              dot={false}
              activeDot={{ r: 4, fill: color }}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
