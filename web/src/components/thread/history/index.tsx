
import { useThreads } from "@/providers/Thread";
import { Thread } from "@langchain/langgraph-sdk";
import { useState, useCallback, useMemo } from "react";

import { getContentString } from "../utils";
import { useQueryState, parseAsBoolean } from "nuqs";
import { useStreamContext } from "@/providers/Stream";
import { Skeleton } from "@/components/ui/skeleton";
import { PanelRightOpen, PanelRightClose } from "lucide-react";
import ProfileCard from "@/components/ProfileCard";
import { groupThreads, prettifyDateLabel } from "./utils";
import { toast } from "sonner";
import { ConfirmationDialog } from "@/components/ui/confirmation-dialog";
import { Trash2 } from "lucide-react";

function ThreadList({
  threads,
  onThreadClick,
}: {
  threads: Thread[];
  onThreadClick?: (threadId: string) => void;
}) {
  const [threadId, setThreadId] = useQueryState("threadId");
  const { messages: currentStreamMessages } = useStreamContext();
  const groupedThreads = groupThreads(threads);
  const [deletingThreadId, setDeletingThreadId] = useState<string | null>(null);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [threadToDelete, setThreadToDelete] = useState<string | null>(null);
  const { deleteThread } = useThreads();

  const handleDeleteClick = (threadId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setThreadToDelete(threadId);
    setShowDeleteConfirm(true);
  };

  const handleDeleteConfirm = useCallback(async () => {
    if (!threadToDelete) return;

    try {
      setDeletingThreadId(threadToDelete);
      const success = await deleteThread(threadToDelete);

      if (success) {
        if (threadToDelete === threadId) {
          setThreadId(null);
        }
        toast.success("Thread deleted successfully");
      } else {
        toast.error("Failed to delete thread");
      }
    } catch (error) {
      console.error("Error deleting thread:", error);
      toast.error("Error deleting thread");
    } finally {
      setDeletingThreadId(null);
      setShowDeleteConfirm(false);
      setThreadToDelete(null);
    }
  }, [threadToDelete, threadId, deleteThread, setThreadId]);

  return (
    <>
      <div className="chat-scrollbar-thin flex h-full w-full flex-col items-start justify-start gap-0.5 overflow-y-auto px-2">
        {Object.entries(groupedThreads).map(([groupName, conversations]) => {
          if (conversations.length === 0) return null;

          return (
            <div key={groupName} className="w-full">
              {/* Group Label */}
              <div className="sticky top-0 z-10 px-2 pb-1.5 pt-4">
                <span className="text-[11px] font-semibold uppercase tracking-wider"
                  style={{ color: "var(--chat-text-tertiary)" }}
                >
                  {prettifyDateLabel(groupName)}
                </span>
              </div>

              {/* Conversations in this group */}
              {conversations.map((t) => {
                const isActive = t.thread_id === threadId;
                const isDeleting = deletingThreadId === t.thread_id;

                let itemText: string = typeof t.metadata?.title === "string" ? t.metadata.title : "New conversation";

                // If active thread and no title, try to get from current stream messages
                if (itemText === "New conversation" && isActive && currentStreamMessages.length > 0) {
                  const humanMessage = currentStreamMessages.find(m => m.type === "human");
                  if (humanMessage) {
                    const content = getContentString(humanMessage.content);
                    if (content) itemText = content;
                  }
                }

                // Fallback to thread values (if present)
                if (
                  itemText === "New conversation" &&
                  typeof t.values === "object" &&
                  t.values &&
                  "messages" in t.values &&
                  Array.isArray(t.values.messages) &&
                  t.values.messages?.length > 0
                ) {
                  const humanMessage = t.values.messages.find(
                    (m: any) =>
                      m.type === "human" ||
                      m.id?.includes("HumanMessage") ||
                      (m.kwargs && m.kwargs.type === "human")
                  );
                  if (humanMessage) {
                    const content = humanMessage.content || (humanMessage.kwargs && humanMessage.kwargs.content) || "";
                    if (content) {
                      itemText = getContentString(content);
                    }
                  } else {
                    const firstMessage = t.values.messages[0];
                    const content = firstMessage.content || (firstMessage.kwargs && firstMessage.kwargs.content) || "";
                    if (content) {
                      itemText = getContentString(content);
                    }
                  }
                }

                return (
                  <div
                    key={t.thread_id}
                    className={`group relative w-full rounded-lg transition-colors duration-150 ${isDeleting ? "pointer-events-none opacity-40" : ""
                      } ${isActive
                        ? ""
                        : "hover:bg-[var(--chat-surface-hover)]"
                      }`}
                    style={isActive ? {
                      backgroundColor: "var(--chat-accent-soft)",
                    } : undefined}
                  >
                    <div className="flex w-full items-center">
                      {/* Thread button */}
                      <button
                        type="button"
                        className={`flex-1 min-w-0 px-3 py-2.5 text-left transition-colors rounded-lg ${isDeleting ? "cursor-not-allowed" : "cursor-pointer"
                          }`}
                        onClick={(e: any) => {
                          e.preventDefault();
                          if (isDeleting) return;
                          onThreadClick?.(t.thread_id);
                          if (t.thread_id === threadId) return;
                          setThreadId(t.thread_id);
                        }}
                        disabled={isDeleting}
                      >
                        <p
                          className="truncate text-sm font-normal leading-snug"
                          style={{
                            color: isActive
                              ? "var(--chat-accent)"
                              : "var(--chat-text-secondary)",
                          }}
                        >
                          {isDeleting ? "Deleting..." : itemText}
                        </p>
                      </button>

                      {/* Delete icon button */}
                      <button
                        disabled={isDeleting}
                        className={`mr-1 flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-md transition-all duration-150 ${isActive
                            ? "text-red-400 hover:bg-[var(--chat-danger-soft)] hover:text-red-300"
                            : "text-transparent group-hover:text-[var(--chat-text-tertiary)] hover:!text-red-400 hover:!bg-[var(--chat-danger-soft)]"
                          } ${isDeleting ? "cursor-not-allowed opacity-50" : ""}`}
                        onClick={(e) => handleDeleteClick(t.thread_id, e)}
                        title="Delete thread"
                        aria-label={`Delete thread ${itemText}`}
                      >
                        {isDeleting ? (
                          <div className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-[var(--chat-text-tertiary)] border-t-red-400" />
                        ) : (
                          <Trash2 className="h-3.5 w-3.5" />
                        )}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>

      {/* Confirmation Dialog */}
      <ConfirmationDialog
        open={showDeleteConfirm}
        onOpenChange={setShowDeleteConfirm}
        title="Delete Thread"
        description="Are you sure you want to delete this thread? This action cannot be undone."
        confirmText="Delete"
        cancelText="Cancel"
        variant="destructive"
        onConfirm={handleDeleteConfirm}
        loading={!!deletingThreadId}
      />
    </>
  );
}

function ThreadHistoryLoading() {
  return (
    <div className="flex h-full w-full flex-col items-start justify-start gap-2 overflow-y-auto px-3 pt-4">
      {Array.from({ length: 20 }).map((_, i) => (
        <Skeleton
          key={`skeleton-${i}`}
          className="h-9 w-full rounded-lg"
          style={{ backgroundColor: "var(--chat-surface)" }}
        />
      ))}
    </div>
  );
}

export default function ThreadHistory({
  onThreadClick,
}: {
  onThreadClick?: (threadId: string) => void;
}) {
  const [chatHistoryOpen, setChatHistoryOpen] = useQueryState(
    "chatHistoryOpen",
    parseAsBoolean.withDefault(true),
  );

  const { threads, threadsLoading } = useThreads();

  return (
    <div
      className="flex h-full w-full flex-col"
      style={{ backgroundColor: "var(--chat-sidebar)" }}
    >
      {/* Header */}
      <div className="flex items-center justify-between px-3 pt-3 pb-1">
        <button
          type="button"
          className="flex h-8 w-8 items-center justify-center rounded-lg transition-colors hover:bg-[var(--chat-surface-hover)]"
          onClick={() => setChatHistoryOpen((p) => !p)}
        >
          {chatHistoryOpen ? (
            <PanelRightOpen className="size-[18px]" style={{ color: "var(--chat-text-secondary)" }} />
          ) : (
            <PanelRightClose className="size-[18px]" style={{ color: "var(--chat-text-secondary)" }} />
          )}
        </button>
        <h1
          className="text-sm font-semibold tracking-tight"
          style={{ color: "var(--chat-text-primary)" }}
        >
          Chat History
        </h1>
      </div>

      {/* Thread list */}
      <div className="flex min-h-0 flex-1 flex-col pt-1">
        {threadsLoading ? (
          <ThreadHistoryLoading />
        ) : (
          <ThreadList threads={threads} onThreadClick={onThreadClick} />
        )}
      </div>

      {/* Profile card at bottom */}
      <div
        className="mt-auto border-t px-1 py-1"
        style={{ borderColor: "var(--chat-border)" }}
      >
        <ProfileCard />
      </div>
    </div>
  );
}
