"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ChevronDown, ChevronUp } from "lucide-react";

export function AdvancedSettings() {
  const [open, setOpen] = useState(false);

  return (
    <div
      className="rounded-2xl p-4"
      style={{
        backgroundColor: "var(--chat-surface-hover)",
        border: "1px solid var(--chat-border)",
      }}
    >
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>
            Advanced Settings
          </p>
          <p className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
            Tune chunking and model configuration.
          </p>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => setOpen((prev) => !prev)}
        >
          {open ? <ChevronUp className="size-4" /> : <ChevronDown className="size-4" />}
          {open ? "Hide" : "Show"}
        </Button>
      </div>
      {open && (
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="chunk-size" style={{ color: "var(--chat-text-secondary)" }}>
              Chunk Size
            </Label>
            <Input id="chunk-size" type="number" defaultValue={800} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="chunk-overlap" style={{ color: "var(--chat-text-secondary)" }}>
              Chunk Overlap
            </Label>
            <Input id="chunk-overlap" type="number" defaultValue={120} />
          </div>
        </div>
      )}
    </div>
  );
}
