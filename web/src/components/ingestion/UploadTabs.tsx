"use client";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { FileIcon, Globe } from "lucide-react";
import { FileUploadCard } from "@/components/ingestion/FileUploadCard";
import { UrlIngestionCard } from "@/components/ingestion/UrlIngestionCard";

export function UploadTabs() {
  return (
    <div
      className="rounded-3xl p-8"
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
        boxShadow: "0 4px 30px -10px rgba(0, 0, 0, 0.1)",
      }}
    >
      <div className="mb-6 space-y-1">
        <h2 className="text-xl font-bold tracking-tight" style={{ color: "var(--chat-text-primary)" }}>
          Ingestion Sources
        </h2>
        <p className="text-sm" style={{ color: "var(--chat-text-tertiary)" }}>
          Select a method to bring new information into your environment.
        </p>
      </div>

      <Tabs defaultValue="upload" className="space-y-8">
        <TabsList className="inline-flex h-11 items-center justify-start rounded-xl bg-[var(--chat-main)] p-1 text-[var(--chat-text-tertiary)] border border-[var(--chat-border-strong)]">
          <TabsTrigger
            value="upload"
            className="inline-flex items-center justify-center gap-2 rounded-lg px-5 py-2 text-sm font-semibold transition-all data-[state=active]:bg-[var(--chat-surface)] data-[state=active]:text-[var(--chat-accent)] data-[state=active]:shadow-sm"
          >
            <FileIcon className="size-4" />
            Upload Files
          </TabsTrigger>
          <TabsTrigger
            value="url"
            className="inline-flex items-center justify-center gap-2 rounded-lg px-5 py-2 text-sm font-semibold transition-all data-[state=active]:bg-[var(--chat-surface)] data-[state=active]:text-[var(--chat-accent)] data-[state=active]:shadow-sm"
          >
            <Globe className="size-4" />
            Add URL
          </TabsTrigger>
        </TabsList>
        <TabsContent value="upload" className="mt-0 ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">
          <FileUploadCard />
        </TabsContent>
        <TabsContent value="url" className="mt-0 ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">
          <UrlIngestionCard />
        </TabsContent>
      </Tabs>
    </div>
  );
}
