"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Link, Loader2, Globe } from "lucide-react";
import { useIngestionStore } from "@/store/ingestionStore";
import { toast } from "sonner";
import { motion } from "framer-motion";

export function UrlIngestionCard() {
  const [url, setUrl] = useState("");
  const { ingestUrl, isIngestingUrl } = useIngestionStore();
  const trimmedUrl = url.trim();

  const isValidHttpUrl = (() => {
    if (!trimmedUrl) return false;
    try {
      const parsed = new URL(trimmedUrl);
      return parsed.protocol === "http:" || parsed.protocol === "https:";
    } catch {
      return false;
    }
  })();

  const handleIngest = async () => {
    if (!isValidHttpUrl) {
      toast.error("Enter a valid absolute HTTP/HTTPS URL.");
      return;
    }
    await ingestUrl(trimmedUrl);
    setUrl("");
  };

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
        <Link className="size-4" style={{ color: "var(--chat-accent)" }} />
        Add a documentation URL or sitemap to ingest directly.
      </div>
      <div
        className="grid gap-3 rounded-xl p-4 text-xs md:grid-cols-2"
        style={{
          backgroundColor: "var(--chat-surface-hover)",
          border: "1px solid var(--chat-border)",
          color: "var(--chat-text-tertiary)",
        }}
      >
        <div className="space-y-1">
          <p className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>
            Allowed
          </p>
          <p>
            Absolute URLs with <span className="font-medium">http://</span> or{" "}
            <span className="font-medium">https://</span>, for example
            <span className="font-medium"> https://docs.example.com</span>.
          </p>
          <p>
            Pages that are publicly reachable and primarily HTML content are
            best for ingestion.
          </p>
        </div>
        <div className="space-y-1">
          <p className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>
            Not Supported
          </p>
          <p>
            Relative URLs, missing protocol, and non-web schemes like{" "}
            <span className="font-medium">ftp:</span>,{" "}
            <span className="font-medium">file:</span>,{" "}
            <span className="font-medium">mailto:</span>,{" "}
            <span className="font-medium">javascript:</span>.
          </p>
          <p>
            Login-protected pages, JS-only rendered pages, or blocked/empty
            pages may ingest with no content.
          </p>
        </div>
      </div>
      
      <motion.div 
        className="grid gap-4 md:grid-cols-[1fr_auto]"
        animate={{ opacity: isIngestingUrl ? 0.7 : 1 }}
      >
        <Input
          placeholder="https://docs.yourdomain.com"
          value={url}
          disabled={isIngestingUrl}
          onKeyDown={(e) => {
            if (e.key === "Enter" && trimmedUrl && !isIngestingUrl) {
              handleIngest();
            }
          }}
          onChange={(event) => setUrl(event.target.value)}
        />
        <Button
          variant="brand"
          className="w-full md:w-[160px] h-10 font-semibold transition-all duration-300 relative overflow-hidden"
          disabled={!trimmedUrl || isIngestingUrl}
          onClick={handleIngest}
        >
          {isIngestingUrl ? (
             <span className="flex items-center gap-2">
               <Loader2 className="size-4 animate-spin" />
               Crawling...
             </span>
          ) : (
             <span className="flex items-center gap-2">
               <Globe className="size-4" />
               Ingest URL
             </span>
          )}
          
          {/* Indeterminate progress bar strip at bottom */}
          {isIngestingUrl && (
            <div className="absolute bottom-0 left-0 h-[3px] w-full overflow-hidden bg-black/20">
              <div className="h-full bg-white/60" style={{
                width: "40%",
                animation: "progress 1.5s infinite linear",
              }} />
            </div>
          )}
        </Button>
      </motion.div>
    </div>
  );
}
