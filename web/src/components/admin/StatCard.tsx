import type { LucideIcon } from "lucide-react";

export function StatCard({
  title,
  value,
  trend,
  icon: Icon,
}: {
  title: string;
  value: string;
  trend?: string;
  icon: LucideIcon;
}) {
  return (
    <div
      className="flex items-center justify-between rounded-xl p-5"
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
      }}
    >
      <div className="space-y-1">
        <p className="text-sm" style={{ color: "var(--chat-text-tertiary)" }}>
          {title}
        </p>
        <p className="text-2xl font-semibold" style={{ color: "var(--chat-text-primary)" }}>
          {value}
        </p>
        {trend ? (
          <p className="text-xs font-medium text-emerald-500">{trend}</p>
        ) : null}
      </div>
      <div
        className="flex size-11 items-center justify-center rounded-xl"
        style={{
          backgroundColor: "var(--chat-accent-soft)",
          color: "var(--chat-accent)",
        }}
      >
        <Icon className="size-5" />
      </div>
    </div>
  );
}
