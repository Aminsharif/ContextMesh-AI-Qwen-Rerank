"use client";

import { useEffect } from "react";
import { ProgressBar } from "@/components/ui/progress-bar";
import { useIngestionStore } from "@/store/ingestionStore";
import { CheckCircle2, Circle, Loader2, XCircle } from "lucide-react";
import { ingestionApi } from "@/lib/api";
import { toast } from "sonner";
import { cn } from "@/lib/utils";

const steps = ["Uploaded", "Extracted", "Chunked", "Embedded", "Stored"];

export function ProcessingTracker() {
  const {
    progress,
    activeStep,
    currentDocumentId,
    setProgress,
    setCurrentDocumentId,
    fetchDocuments,
    documents,
  } = useIngestionStore();

  useEffect(() => {
    if (!currentDocumentId) return;
    let active = true;
    const mapStep = (value: number, status?: string) => {
      if (status === "failed") return -1;
      if (status === "completed") return 5;
      if (value >= 95) return 4;
      if (value >= 70) return 3;
      if (value >= 40) return 2;
      if (value >= 20) return 1;
      return 0;
    };
    const poll = async () => {
      try {
        const data = (await ingestionApi.status(currentDocumentId)) as {
          progress_percent?: number;
          status?: string;
          error_message?: string;
        };
        if (!active) return;

        if (data?.status === "failed") {
          toast.error(data.error_message || "Ingestion failed");
          setProgress(0, -1);
          setCurrentDocumentId(null);
          fetchDocuments();
          return;
        }

        if (data?.status === "completed") {
          setProgress(100, 5);
          setCurrentDocumentId(null);
          fetchDocuments();
          return;
        }

        const percent = Math.max(0, Math.min(100, Number(data?.progress_percent ?? 0)));
        const step = mapStep(percent, data?.status);
        setProgress(percent, step);
      } catch {
        if (!active) return;
      }
    };
    poll();
    const intervalId = window.setInterval(poll, 4000);
    return () => {
      active = false;
      window.clearInterval(intervalId);
    };
  }, [currentDocumentId, fetchDocuments, setCurrentDocumentId, setProgress]);

  const currentDocument = currentDocumentId
    ? documents.find((doc) => doc.id === currentDocumentId)
    : undefined;

  const displayProgress = progress;
  const clampedProgress = Math.max(0, Math.min(100, Math.round(displayProgress)));
  
  const displayActiveStep = activeStep;
  const displayStatus = 
    displayActiveStep === -1 
      ? "Failed" 
      : displayActiveStep === 5 
        ? "Completed" 
        : currentDocumentId 
          ? "Processing"
          : undefined;

  const isIdle = !currentDocumentId && clampedProgress === 0 && displayActiveStep === 0;

  return (
    <div
      className="rounded-3xl p-8"
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
        boxShadow: "0 4px 30px -10px rgba(0, 0, 0, 0.1)",
      }}
    >
      <div className="space-y-8">
        <div className="flex items-center justify-between">
          <div className="space-y-1">
            <h2 className="text-xl font-bold tracking-tight" style={{ color: "var(--chat-text-primary)" }}>
              Ingestion Pipeline
            </h2>
            <p className="text-sm" style={{ color: "var(--chat-text-tertiary)" }}>
              Follow the live workflow from extraction to vector storage.
            </p>
          </div>
          <div className="flex flex-col items-end gap-1">
            <p
              className="text-lg font-bold tabular-nums"
              style={{ color: displayActiveStep === -1 ? "var(--chat-danger)" : "var(--chat-text-primary)" }}
            >
              {isIdle
                ? "Idle"
                : displayStatus === "Completed"
                  ? "Successfully Completed"
                  : displayActiveStep === -1
                    ? "Processing Failed"
                    : `${clampedProgress}%`}
            </p>
            {!isIdle && (
              <div className="flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-[var(--chat-surface-active)] text-[10px] font-bold uppercase tracking-widest border border-[var(--chat-border)]" style={{ color: "var(--chat-text-secondary)" }}>
                <div className={cn("size-1.5 rounded-full", displayActiveStep === -1 ? "bg-rose-500" : displayStatus === "Completed" ? "bg-emerald-500" : "bg-blue-500 animate-pulse")} />
                {displayStatus || "Processing"}
              </div>
            )}
          </div>
        </div>

        <div className="space-y-4">
          <ProgressBar
            value={displayActiveStep === -1 ? 100 : clampedProgress}
            className={cn(
              "h-2.5 rounded-full bg-[var(--chat-main)]",
              displayActiveStep === -1 ? "bg-rose-500/10 [&>div]:bg-rose-500" : "[&>div]:bg-gradient-to-r [&>div]:from-[var(--chat-accent)] [&>div]:to-blue-500"
            )}
          />

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {steps.map((step, index) => {
              let status = "pending";
              if (isIdle) {
                status = "pending";
              } else if (displayActiveStep === -1) {
                status = "failed";
              } else if (index < displayActiveStep) {
                status = "completed";
              } else if (index === displayActiveStep) {
                status = "active";
              }

              return (
                <div
                  key={step}
                  className={cn(
                    "relative flex items-center gap-3 rounded-2xl px-4 py-3 transition-all duration-300 border",
                    status === "failed" ? "bg-rose-500/5 border-rose-500/20" :
                      status === "active" ? "bg-[var(--chat-accent-soft)] border-[var(--chat-accent)]" :
                        status === "completed" ? "bg-emerald-500/5 border-emerald-500/20" :
                          "bg-[var(--chat-main)] border-[var(--chat-border-strong)]"
                  )}
                >
                  <div className={cn(
                    "flex shrink-0 items-center justify-center size-8 rounded-lg",
                    status === "completed" ? "bg-emerald-500 text-white" :
                      status === "active" ? "bg-[var(--chat-accent)] text-white" :
                        status === "failed" ? "bg-rose-500 text-white" :
                          "bg-[var(--chat-surface-hover)] text-[var(--chat-text-tertiary)]"
                  )}>
                    {status === "completed" && (
                      <CheckCircle2 className="size-4" />
                    )}
                    {status === "active" && (
                      <Loader2 className="size-4 animate-spin" />
                    )}
                    {status === "pending" && (
                      <Circle className="size-4" />
                    )}
                    {status === "failed" && (
                      <XCircle className="size-4" />
                    )}
                  </div>
                  <span
                    className="text-xs font-bold tracking-tight"
                    style={{
                      color: status === "failed"
                        ? "#ef4444"
                        : status === "completed" || status === "active"
                          ? "var(--chat-text-primary)"
                          : "var(--chat-text-secondary)",
                    }}
                  >
                    {step}
                  </span>

                  {status === "active" && (
                    <div className="absolute -top-1.5 -right-1.5 flex h-4 w-4">
                      <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[var(--chat-accent)] opacity-75"></span>
                      <span className="relative inline-flex rounded-full h-4 w-4 bg-[var(--chat-accent)]"></span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
