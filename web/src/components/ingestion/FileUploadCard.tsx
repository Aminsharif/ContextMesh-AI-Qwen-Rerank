"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { useIngestionStore } from "@/store/ingestionStore";
import { formatBytes } from "@/lib/ingestion";
import { FileText, UploadCloud, X, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { motion, AnimatePresence } from "framer-motion";

export function FileUploadCard() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);
  const { files, addFiles, clearFiles, removeFile, uploadFiles, isUploading } =
    useIngestionStore();

  const allowedExtensions = [
    ".pdf",
    ".docx",
    ".doc",
    ".txt",
    ".xlsx",
    ".xls",
    ".csv",
    ".pptx",
    ".ppt",
  ];

  const handleFiles = (fileList: FileList | File[]) => {
    if (isUploading) return;
    const nextFiles = Array.from(fileList);
    if (nextFiles.length > 1) {
      toast.error("Only one file can be uploaded at a time.");
    }
    const nextFile = nextFiles[0];
    if (!nextFile) return;
    const filtered = [nextFile].filter((file) => {
      const ext = `.${file.name.split(".").pop()?.toLowerCase() ?? ""}`;
      return allowedExtensions.includes(ext);
    });
    const rejected = filtered.length ? 0 : 1;
    if (rejected > 0) {
      toast.error("Only PDF, DOCX, DOC, TXT, XLSX, XLS, CSV, PPTX, PPT files are allowed.");
    }
    if (filtered.length) {
      clearFiles();
      addFiles(filtered);
    }
  };

  return (
    <div className="space-y-6">
      <div
        className={`relative flex flex-col items-center justify-center gap-3 rounded-2xl border-2 border-dashed px-6 py-10 text-center transition-all duration-300 ${isUploading ? 'opacity-60 cursor-not-allowed' : 'cursor-pointer'}`}
        style={{
          borderColor: isDragging && !isUploading ? "var(--chat-accent)" : "var(--chat-border-strong)",
          backgroundColor: isDragging && !isUploading ? "var(--chat-accent-soft)" : "var(--chat-surface-hover)",
        }}
        onDragOver={(event) => {
          event.preventDefault();
          if (!isUploading) setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setIsDragging(false);
          if (event.dataTransfer.files?.length && !isUploading) {
            handleFiles(event.dataTransfer.files);
          }
        }}
        onClick={() => !isUploading && inputRef.current?.click()}
        role="button"
        tabIndex={0}
      >
        <div
          className="flex size-12 items-center justify-center rounded-2xl transition-transform duration-300"
          style={{
            backgroundColor: "var(--chat-accent-soft)",
            color: "var(--chat-accent)",
            transform: isDragging ? "scale(1.1)" : "scale(1)",
          }}
        >
          <UploadCloud className="size-5" />
        </div>
        <div>
          <p className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>
            Drag &amp; drop files here, or click to browse
          </p>
          <p className="text-xs mt-1" style={{ color: "var(--chat-text-tertiary)" }}>
            PDF, DOCX, DOC, TXT, XLSX, XLS, CSV, PPTX, PPT supported up to 50 MB.
          </p>
        </div>
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.docx,.doc,.txt,.xlsx,.xls,.csv,.pptx,.ppt"
          className="hidden"
          disabled={isUploading}
          onChange={(event) => {
            if (event.target.files) {
              handleFiles(event.target.files);
            }
            event.target.value = "";
          }}
        />
        
        {/* Animated processing overlay */}
        <AnimatePresence>
          {isUploading && (
            <motion.div 
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="absolute inset-0 rounded-xl bg-[var(--chat-surface)] flex flex-col items-center justify-center bg-opacity-80 backdrop-blur-sm z-10"
            >
               <Loader2 className="size-8 text-[var(--chat-accent)] animate-spin mb-2" />
               <p className="text-sm font-semibold text-[var(--chat-accent)]">Uploading data...</p>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      <AnimatePresence>
        {files.length > 0 && (
          <motion.div 
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="space-y-3 overflow-hidden"
          >
            {files.map((file, index) => (
              <motion.div
                layout
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.95 }}
                key={`${file.name}-${index}`}
                className="flex items-center justify-between rounded-xl px-4 py-3"
                style={{
                  backgroundColor: "var(--chat-surface-hover)",
                  border: "1px solid var(--chat-border)",
                }}
              >
                <div className="flex items-center gap-3">
                  <div
                    className="flex size-10 items-center justify-center rounded-xl"
                    style={{
                      backgroundColor: "var(--chat-surface-active)",
                      color: "var(--chat-text-secondary)",
                    }}
                  >
                    <FileText className="size-4" />
                  </div>
                  <div>
                    <p className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>
                      {file.name}
                    </p>
                    <p className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
                      {formatBytes(file.size)}
                    </p>
                  </div>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  disabled={isUploading}
                  className="hover:bg-red-500/10 hover:text-red-500"
                  onClick={(event) => {
                    event.stopPropagation();
                    removeFile(index);
                  }}
                >
                  <X className="size-4" />
                </Button>
              </motion.div>
            ))}
          </motion.div>
        )}
      </AnimatePresence>

      <Button
        type="button"
        variant="brand"
        className="w-full h-11 text-sm font-semibold transition-all duration-300 relative overflow-hidden"
        disabled={!files.length || isUploading}
        onClick={uploadFiles}
      >
        {isUploading ? (
          <span className="flex items-center gap-2">
            <Loader2 className="size-4 animate-spin" />
            Processing Document...
          </span>
        ) : (
          <span className="flex items-center gap-2">
            <UploadCloud className="size-4" />
            Start Ingestion
          </span>
        )}
        
        {/* Indeterminate progress bar strip at bottom */}
        {isUploading && (
          <div className="absolute bottom-0 left-0 h-1 w-full overflow-hidden bg-black/20">
            <div className="h-full bg-white/50 animate-[pulse_1.5s_ease-in-out_infinite]" style={{
              width: "100%",
              transformOrigin: "left",
              animation: "progress 1.5s infinite linear",
            }} />
          </div>
        )}
      </Button>
    </div>
  );
}
