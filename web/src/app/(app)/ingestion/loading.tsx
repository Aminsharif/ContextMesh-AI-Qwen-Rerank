import { Skeleton } from "@/components/ui/skeleton";

export default function Loading() {
  return (
    <div className="min-h-screen" style={{ backgroundColor: "var(--chat-main)" }}>
      <div className="mx-auto max-w-7xl space-y-10 p-6">
        <div
          className="space-y-3 rounded-2xl p-6"
          style={{
            backgroundColor: "var(--chat-surface)",
            border: "1px solid var(--chat-border)",
          }}
        >
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-7 w-60" />
          <Skeleton className="h-4 w-96" />
        </div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={index} className="h-24 rounded-2xl" />
          ))}
        </div>
        <Skeleton className="h-64 rounded-2xl" />
        <Skeleton className="h-40 rounded-2xl" />
        <Skeleton className="h-72 rounded-2xl" />
      </div>
    </div>
  );
}
