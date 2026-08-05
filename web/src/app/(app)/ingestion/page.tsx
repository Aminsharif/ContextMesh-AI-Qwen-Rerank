"use client";

import { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { LayoutDashboard, FileUp, Database as DbIcon } from "lucide-react";
import { IngestionHeader } from "@/components/ingestion/IngestionHeader";
import { StatsCards } from "@/components/ingestion/StatsCards";
import { UploadTabs } from "@/components/ingestion/UploadTabs";
import { ProcessingTracker } from "@/components/ingestion/ProcessingTracker";
import { DocumentsTable } from "@/components/ingestion/DocumentsTable";
import { Topbar } from "@/components/admin/Topbar";

type ViewMode = "overview" | "sources" | "documents";

export default function IngestionPage() {
  const [activeView, setActiveView] = useState<ViewMode>("overview");

  const views = [
    { id: "overview", label: "Overview", icon: LayoutDashboard },
    { id: "sources", label: "Add Sources", icon: FileUp },
    { id: "documents", label: "Document Library", icon: DbIcon },
  ] as const;

  return (
    <div className="min-h-screen" style={{ backgroundColor: "var(--chat-main)" }}>
      <Topbar showActions={false} variant="contained" />
      <div className="mx-auto max-w-7xl space-y-6 p-4 sm:space-y-8 sm:p-6 lg:space-y-10 lg:p-8">

        {/* Animated Header */}
        <motion.div
          initial={{ opacity: 0, y: -20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5 }}
        >
          <IngestionHeader />
        </motion.div>

        {/* Interactive Navigation Pills */}
        <motion.div
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, delay: 0.1 }}
          className="flex flex-wrap items-center gap-2 rounded-2xl p-2"
          style={{
            backgroundColor: "var(--chat-surface)",
            border: "1px solid var(--chat-border)",
            boxShadow: "0 4px 20px -5px rgba(0,0,0,0.05)"
          }}
        >
          {views.map((view) => {
            const isActive = activeView === view.id;
            const Icon = view.icon;
            return (
              <button
                key={view.id}
                onClick={() => setActiveView(view.id)}
                className={`group relative flex flex-1 sm:flex-none items-center justify-center gap-2 rounded-xl px-5 py-3 text-sm font-semibold transition-all duration-300 ${isActive
                    ? "text-[var(--chat-accent)] shadow-sm"
                    : "text-[var(--chat-text-tertiary)] hover:text-[var(--chat-text-primary)] hover:bg-[var(--chat-main)]"
                  }`}
              >
                {isActive && (
                  <motion.div
                    layoutId="active-pill"
                    className="absolute inset-0 rounded-xl bg-[var(--chat-main)]"
                    style={{ border: "1px solid var(--chat-border-strong)" }}
                    transition={{ type: "spring", bounce: 0.2, duration: 0.6 }}
                  />
                )}
                <span className="relative z-10 flex items-center gap-2">
                  <Icon className={`size-4 transition-transform duration-300 ${isActive ? "scale-110" : "group-hover:scale-110"}`} />
                  {view.label}
                </span>
              </button>
            );
          })}
        </motion.div>

        {/* Dynamic Content Area */}
        <div className="relative min-h-[500px]">
          <AnimatePresence mode="wait">
            {activeView === "overview" && (
              <motion.div
                key="overview"
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 20 }}
                transition={{ duration: 0.3 }}
                className="space-y-6 sm:space-y-8"
              >
                <StatsCards />
                <ProcessingTracker />
              </motion.div>
            )}

            {activeView === "sources" && (
              <motion.div
                key="sources"
                initial={{ opacity: 0, x: -10, scale: 0.98 }}
                animate={{ opacity: 1, x: 0, scale: 1 }}
                exit={{ opacity: 0, x: 10, scale: 0.98 }}
                transition={{ duration: 0.3 }}
                className="space-y-6 sm:space-y-8"
              >
                <UploadTabs />
                <ProcessingTracker />
              </motion.div>
            )}

            {activeView === "documents" && (
              <motion.div
                key="documents"
                initial={{ opacity: 0, x: -10, scale: 0.98 }}
                animate={{ opacity: 1, x: 0, scale: 1 }}
                exit={{ opacity: 0, x: 10, scale: 0.98 }}
                transition={{ duration: 0.3 }}
              >
                <DocumentsTable />
              </motion.div>
            )}
          </AnimatePresence>
        </div>

      </div>
    </div>
  );
}
