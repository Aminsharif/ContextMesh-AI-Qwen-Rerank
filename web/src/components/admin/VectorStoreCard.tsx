import { Badge } from "@/components/ui/badge";

export function VectorStoreCard({
  name,
  index,
  dimension,
  vectors,
  status,
  lastSync,
  warning,
}: {
  name: string;
  index: string;
  dimension: number;
  vectors: string;
  status: string;
  lastSync: string;
  warning?: string;
}) {
  return (
    <div
      className="rounded-2xl p-5 space-y-4"
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
      }}
    >
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>
            {name}
          </p>
          <p className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
            Index: {index}
          </p>
        </div>
        <Badge variant={status === "Healthy" ? "secondary" : "outline"}>
          {status}
        </Badge>
      </div>
      <div className="grid grid-cols-2 gap-3 text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
        <div>Dimension: {dimension}</div>
        <div>Vectors: {vectors}</div>
        <div className="col-span-2">Last sync {lastSync}</div>
      </div>
      {warning ? (
        <div
          className="rounded-xl px-3 py-2 text-xs"
          style={{
            border: "1px solid rgba(251, 191, 36, 0.4)",
            backgroundColor: "rgba(251, 191, 36, 0.1)",
            color: "#d97706",
          }}
        >
          {warning}
        </div>
      ) : null}
    </div>
  );
}
