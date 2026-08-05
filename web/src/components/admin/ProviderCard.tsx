import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";

export function ProviderCard({
  name,
  status,
  models,
  lastUsed,
}: {
  name: string;
  status: string;
  models: number;
  lastUsed: string;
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
            {models} models available
          </p>
        </div>
        <Badge variant={status === "Connected" ? "secondary" : "outline"}>
          {status}
        </Badge>
      </div>
      <div className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
        Last used {lastUsed}
      </div>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" className="flex-1">
          Edit
        </Button>
        <Button variant="brand" size="sm" className="flex-1">
          Test
        </Button>
      </div>
    </div>
  );
}
