"use client";

import { Button } from "@/components/ui/button";
import { FilePlus } from "lucide-react";

export function EmptyState() {
  return (
    <div
      className="flex flex-col items-center justify-center gap-3 rounded-2xl border-2 border-dashed p-10 text-center"
      style={{
        borderColor: "var(--chat-border-strong)",
        backgroundColor: "var(--chat-surface-hover)",
      }}
    >
      <div
        className="flex size-12 items-center justify-center rounded-2xl"
        style={{
          backgroundColor: "var(--chat-accent-soft)",
          color: "var(--chat-accent)",
        }}
      >
        <FilePlus className="size-5" />
      </div>
      <div className="space-y-1">
        <p className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>
          No documents ingested yet
        </p>
        <p className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
          Upload files or add URLs to start building your knowledge base.
        </p>
      </div>
      <Button variant="brand" size="sm">
        Upload Files
      </Button>
    </div>
  );
}
