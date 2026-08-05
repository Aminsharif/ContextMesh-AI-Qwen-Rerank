import React from "react";
import { File, X as XIcon } from "lucide-react";
import type { Base64ContentBlock } from "@langchain/core/messages";
import { cn } from "@/lib/utils";
import Image from "next/image";
export interface MultimodalPreviewProps {
  block: Base64ContentBlock;
  removable?: boolean;
  onRemove?: () => void;
  className?: string;
  size?: "sm" | "md" | "lg";
}

export const MultimodalPreview: React.FC<MultimodalPreviewProps> = ({
  block,
  removable = false,
  onRemove,
  className,
  size = "md",
}) => {
  // Image block
  if (
    block.type === "image" &&
    block.source_type === "base64" &&
    typeof block.mime_type === "string" &&
    block.mime_type.startsWith("image/")
  ) {
    const url = `data:${block.mime_type};base64,${block.data}`;
    let imgClass: string = "rounded-lg object-cover h-16 w-16 text-lg";
    if (size === "sm") imgClass = "rounded-lg object-cover h-10 w-10 text-base";
    if (size === "lg") imgClass = "rounded-lg object-cover h-24 w-24 text-xl";
    return (
      <div className={cn("relative inline-block", className)}>
        <Image
          src={url}
          alt={String(block.metadata?.name || "uploaded image")}
          className={imgClass}
          style={{ border: "1px solid var(--chat-border)" }}
          width={size === "sm" ? 16 : size === "md" ? 32 : 48}
          height={size === "sm" ? 16 : size === "md" ? 32 : 48}
        />
        {removable && (
          <button
            type="button"
            className="absolute top-1 right-1 z-10 rounded-full p-0.5 transition-colors"
            style={{
              backgroundColor: "var(--chat-surface-active)",
              color: "var(--chat-text-primary)",
            }}
            onClick={onRemove}
            aria-label="Remove image"
          >
            <XIcon className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    );
  }

  // PDF block
  if (
    block.type === "file" &&
    block.source_type === "base64" &&
    block.mime_type === "application/pdf"
  ) {
    const filename =
      block.metadata?.filename || block.metadata?.name || "PDF file";
    return (
      <div
        className={cn(
          "relative flex items-start gap-2 rounded-lg px-3 py-2.5",
          className,
        )}
        style={{
          backgroundColor: "var(--chat-surface)",
          border: "1px solid var(--chat-border)",
        }}
      >
        <div className="flex flex-shrink-0 flex-col items-start justify-start">
          <File
            className={cn(
              size === "sm" ? "h-5 w-5" : "h-7 w-7",
            )}
            style={{ color: "var(--chat-accent)" }}
          />
        </div>
        <span
          className="min-w-0 flex-1 text-sm break-all"
          style={{
            color: "var(--chat-text-primary)",
            wordBreak: "break-all",
            whiteSpace: "pre-wrap",
          }}
        >
          {String(filename)}
        </span>
        {removable && (
          <button
            type="button"
            className="ml-2 self-start rounded-full p-1 transition-colors"
            style={{
              backgroundColor: "var(--chat-surface-hover)",
              color: "var(--chat-text-secondary)",
            }}
            onClick={onRemove}
            aria-label="Remove PDF"
          >
            <XIcon className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    );
  }

  // Fallback for unknown types
  return (
    <div
      className={cn(
        "flex items-center gap-2 rounded-lg px-3 py-2.5",
        className,
      )}
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
        color: "var(--chat-text-tertiary)",
      }}
    >
      <File className="h-5 w-5 flex-shrink-0" />
      <span className="truncate text-xs">Unsupported file type</span>
      {removable && (
        <button
          type="button"
          className="ml-2 rounded-full p-1 transition-colors"
          style={{
            backgroundColor: "var(--chat-surface-hover)",
            color: "var(--chat-text-tertiary)",
          }}
          onClick={onRemove}
          aria-label="Remove file"
        >
          <XIcon className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
};
