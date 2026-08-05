import { CheckCircle2 } from "lucide-react";

type ActivityItem = {
  id: string;
  message: string;
  created_at?: string | null;
};

type ActivityFeedProps = {
  activities: ActivityItem[];
  isLoading?: boolean;
};

export function ActivityFeed({ activities, isLoading = false }: ActivityFeedProps) {
  const formatTime = (value?: string | null) => {
    if (!value) return "";
    const timestamp = new Date(value);
    if (Number.isNaN(timestamp.getTime())) return "";
    return timestamp.toLocaleString();
  };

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
          Recent Activity
        </p>
        <p className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
          Live system updates from the last 24 hours.
        </p>
      </div>
      <div className="space-y-2">
        {activities.length > 0 ? (
          activities.map((activity) => (
            <div
              key={activity.id}
              className="flex items-start gap-3 rounded-lg px-3 py-2.5 text-sm"
              style={{
                backgroundColor: "var(--chat-surface-hover)",
                border: "1px solid var(--chat-border)",
              }}
            >
              <CheckCircle2
                className="mt-0.5 size-4 flex-shrink-0 text-emerald-500"
              />
              <div className="space-y-0.5">
                <p style={{ color: "var(--chat-text-primary)" }}>{activity.message}</p>
                {activity.created_at ? (
                  <p className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
                    {formatTime(activity.created_at)}
                  </p>
                ) : null}
              </div>
            </div>
          ))
        ) : (
          <div
            className="rounded-lg px-3 py-3 text-sm"
            style={{
              backgroundColor: "var(--chat-surface-hover)",
              color: "var(--chat-text-tertiary)",
            }}
          >
            {isLoading ? "Loading activity..." : "No activity in the last 24 hours."}
          </div>
        )}
      </div>
    </div>
  );
}
