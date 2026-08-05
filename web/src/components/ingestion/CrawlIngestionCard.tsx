"use client";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Globe } from "lucide-react";

export function CrawlIngestionCard() {
  return (
    <div className="space-y-4">
      <div
        className="flex items-center gap-3 rounded-xl px-4 py-3 text-sm"
        style={{
          backgroundColor: "var(--chat-surface-hover)",
          border: "1px solid var(--chat-border)",
          color: "var(--chat-text-secondary)",
        }}
      >
        <Globe className="size-4" style={{ color: "var(--chat-accent)" }} />
        Configure a crawl depth to index full documentation sites.
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="crawl-url" style={{ color: "var(--chat-text-secondary)" }}>
            Root URL
          </Label>
          <Input id="crawl-url" placeholder="https://docs.yourdomain.com" />
        </div>
        <div className="space-y-2">
          <Label style={{ color: "var(--chat-text-secondary)" }}>Crawl Depth</Label>
          <Select defaultValue="2">
            <SelectTrigger className="w-full">
              <SelectValue placeholder="Select depth" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="1">Depth 1</SelectItem>
              <SelectItem value="2">Depth 2</SelectItem>
              <SelectItem value="3">Depth 3</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>
      <Button variant="brand" className="w-full md:w-auto">
        Start Crawl
      </Button>
    </div>
  );
}
