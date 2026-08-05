"use client";

import type { DocumentRecord } from "@/types/document";
import { Button } from "@/components/ui/button";
import { ProgressBar } from "@/components/ui/progress-bar";
import {
  Dropdown,
  DropdownContent,
  DropdownItem,
  DropdownSeparator,
  DropdownTrigger,
} from "@/components/ui/dropdown";
import { FileText, Globe, MoreHorizontal, Server } from "lucide-react";

function typeIcon(type: DocumentRecord["type"]) {
  if (type === "URL") return Globe;
  if (type === "Crawl") return Server;
  return FileText;
}

export function DocumentRow({
  document,
  onView,
  onReindex,
  onRename,
  onDelete,
  disabled = false,
}: {
  document: DocumentRecord;
  onView: (document: DocumentRecord) => void;
  onReindex: (document: DocumentRecord) => void;
  onRename: (document: DocumentRecord) => void;
  onDelete: (document: DocumentRecord) => void;
  disabled?: boolean;
}) {
  const Icon = typeIcon(document.type);

  return (
    <tr
      className="group transition-all duration-200 hover:bg-[var(--chat-surface-hover)]"
    >
      <td className="py-5 px-6">
        <div className="flex items-center gap-4">
          <div
            className="flex size-11 items-center justify-center rounded-2xl shadow-sm transition-transform group-hover:scale-105"
            style={{
              backgroundColor: "var(--chat-surface-active)",
              color: "var(--chat-text-secondary)",
              border: "1px solid var(--chat-border)",
            }}
          >
            <Icon className="size-5" />
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-bold tracking-tight" style={{ color: "var(--chat-text-primary)" }}>
              {document.name}
            </p>
            <p className="text-[11px] font-medium uppercase tracking-wider opacity-60" style={{ color: "var(--chat-text-tertiary)" }}>
              Uploaded {document.uploadedAt}
            </p>
          </div>
        </div>
      </td>
      <td className="px-5">
        <span className="inline-flex items-center rounded-md bg-[var(--chat-surface-active)] px-2 py-1 text-[10px] font-bold uppercase tracking-widest border border-[var(--chat-border)]" style={{ color: "var(--chat-text-secondary)" }}>
          {document.type}
        </span>
      </td>
      <td className="px-5 text-sm font-medium" style={{ color: "var(--chat-text-secondary)" }}>
        {document.size}
      </td>
      <td className="px-5 text-sm font-medium" style={{ color: "var(--chat-text-secondary)" }}>
        {document.chunks || "—"}
      </td>
      <td className="px-5">
        <div className="flex flex-col gap-2">
          {document.status === "Completed" && (
            <div className="inline-flex items-center w-fit gap-1.5 rounded-full bg-emerald-500/10 px-2.5 py-1 text-[11px] font-bold text-emerald-500 border border-emerald-500/20">
              <div className="size-1.5 rounded-full bg-emerald-500 animate-pulse" />
              COMPLETED
            </div>
          )}
          {document.status === "Failed" && (
            <div className="inline-flex items-center w-fit gap-1.5 rounded-full bg-rose-500/10 px-2.5 py-1 text-[11px] font-bold text-rose-500 border border-rose-500/20">
              <div className="size-1.5 rounded-full bg-rose-500" />
              FAILED
            </div>
          )}
          {document.status === "Processing" && (
            <div className="inline-flex items-center w-fit gap-1.5 rounded-full bg-blue-500/10 px-2.5 py-1 text-[11px] font-bold text-blue-500 border border-blue-500/20">
              <div className="size-1.5 rounded-full bg-blue-500 animate-bounce" />
              PROCESSING
            </div>
          )}

          {document.status === "Processing" ? (
            <div className="flex items-center gap-2">
              <ProgressBar
                value={Math.max(0, Math.min(100, document.progress))}
                className="h-1.5 w-24 bg-blue-500/10"
              />
              <span className="text-[10px] font-bold text-blue-500">
                {Math.max(0, Math.min(100, Math.round(document.progress)))}%
              </span>
            </div>
          ) : null}
        </div>
      </td>
      <td className="px-6 text-right">
        <Dropdown>
          <DropdownTrigger asChild>
            <Button variant="ghost" size="icon" className="rounded-xl hover:bg-[var(--chat-surface-hover)]" disabled={disabled}>
              <MoreHorizontal className="size-5" />
            </Button>
          </DropdownTrigger>
          <DropdownContent align="end" className="min-w-[160px] rounded-xl shadow-xl border-[var(--chat-border-strong)]">
            <DropdownItem onSelect={() => onView(document)} disabled={disabled} className="rounded-lg">
              View details
            </DropdownItem>
            <DropdownItem onSelect={() => onReindex(document)} disabled={disabled} className="rounded-lg">
              Reindex content
            </DropdownItem>
            <DropdownItem onSelect={() => onRename(document)} disabled={disabled} className="rounded-lg">
              Rename document
            </DropdownItem>
            <DropdownSeparator />
            <DropdownItem
              className="text-rose-500 focus:text-rose-600 focus:bg-rose-500/10 rounded-lg"
              onSelect={() => onDelete(document)}
              disabled={disabled}
            >
              Delete document
            </DropdownItem>
          </DropdownContent>
        </Dropdown>
      </td>
    </tr>
  );
}
