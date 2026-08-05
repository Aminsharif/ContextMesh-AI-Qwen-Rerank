import { v4 as uuidv4 } from "uuid";
import {
  useState,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  FormEvent,
  ReactNode,
} from "react";
import { motion } from "framer-motion";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { useStreamContext } from "@/providers/Stream";

import { Checkpoint, Message } from "@langchain/langgraph-sdk";
import { AssistantMessage, AssistantMessageLoading } from "./messages/ai";
import { HumanMessage } from "./messages/human";
import {
  DO_NOT_RENDER_ID_PREFIX,
  ensureToolCallsHaveResponses,
} from "@/lib/ensure-tool-responses";
import { getContentString } from "./utils";
import { KnowledgeLogoSVG } from "../icons/langgraph";
import { TooltipIconButton } from "./tooltip-icon-button";
import {
  ArrowDown,

  PanelRightOpen,
  PanelRightClose,
  SquarePen,
  XIcon,
  Plus,
  Eye,
  Send,
  Square,
} from "lucide-react";
import { useQueryState, parseAsBoolean } from "nuqs";
import { StickToBottom, useStickToBottomContext } from "use-stick-to-bottom";
import ThreadHistory from "./history";
import { toast } from "sonner";
import { useMediaQuery } from "@/hooks/useMediaQuery";
import { useFileUpload } from "@/hooks/use-file-upload";
import { ContentBlocksPreview } from "./ContentBlocksPreview";
import {
  useArtifactOpen,
  ArtifactContent,
  ArtifactTitle,
} from "./artifact";
import { useAuthContext } from "@/providers/Auth";
import { useThreads } from "@/providers/Thread";
import { ingestionApi } from "@/lib/api";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Input } from "../ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "../ui/dialog";


type SelectableDoc = {
  id: string;
  name: string;
};

type IngestionDocApiItem = {
  id: string;
  file_name?: string | null;
  source_url?: string | null;
};

const DOCS_PAGE_SIZE = 8;

function isLikelyNodeResponse(content: string): boolean {
  const normalized = content.trim();
  if (!normalized.startsWith("{") || !normalized.endsWith("}")) {
    return false;
  }
  try {
    const parsed = JSON.parse(normalized) as Record<string, unknown>;
    if (!parsed || typeof parsed !== "object") return false;
    const keys = Object.keys(parsed);
    if (!keys.length) return false;
    const nodeResponseKeys = ["binary_score", "score", "reason", "grade"];
    return nodeResponseKeys.some((key) => keys.includes(key));
  } catch {
    return false;
  }
}

function StickyToBottomContent(props: {
  content: ReactNode;
  footer?: ReactNode;
  className?: string;
  contentClassName?: string;
}) {
  const context = useStickToBottomContext();
  return (
    <div
      ref={context.scrollRef}
      style={{ width: "100%", height: "100%" }}
      className={props.className}
    >
      <div
        ref={context.contentRef}
        className={props.contentClassName}
      >
        {props.content}
      </div>

      {props.footer}
    </div>
  );
}

function ScrollToBottom(props: { className?: string }) {
  const { isAtBottom, scrollToBottom } = useStickToBottomContext();

  if (isAtBottom) return null;
  return (
    <button
      type="button"
      className={cn(
        "flex h-8 w-8 items-center justify-center rounded-full transition-all duration-200",
        props.className,
      )}
      style={{
        backgroundColor: "var(--chat-surface-hover)",
        border: "1px solid var(--chat-border-strong)",
        color: "var(--chat-text-secondary)",
      }}
      onClick={() => scrollToBottom()}
    >
      <ArrowDown className="h-4 w-4" />
    </button>
  );
}

export function Thread() {

  const [artifactOpen, closeArtifact] = useArtifactOpen();
  const { selectedModel, cancelRun, threads, updateThreadMetadata } = useThreads();
  const [threadId, _setThreadId] = useQueryState("threadId");
  const [chatHistoryOpen, setChatHistoryOpen] = useQueryState(
    "chatHistoryOpen",
    parseAsBoolean.withDefault(true),
  );
  const [hideToolCalls] = useQueryState(
    "hideToolCalls",
    parseAsBoolean.withDefault(false),
  );
  const [input, setInput] = useState("");
  const [showContinueAfterCancel, setShowContinueAfterCancel] = useState(false);
  const {
    contentBlocks,
    setContentBlocks,
    handleFileUpload,
    dropRef,
    removeBlock,
    dragOver,
    handlePaste,
  } = useFileUpload();
  const [firstTokenReceived, setFirstTokenReceived] = useState(false);
  const isLargeScreen = useMediaQuery("(min-width: 1024px)");
  const [hasMounted, setHasMounted] = useState(false);
  const [docsModalOpen, setDocsModalOpen] = useState(false);
  const [selectedDocsModalOpen, setSelectedDocsModalOpen] = useState(false);
  const [availableDocs, setAvailableDocs] = useState<SelectableDoc[]>([]);
  const [selectedDocs, setSelectedDocs] = useState<Record<string, string>>({});
  const [docsSearch, setDocsSearch] = useState("");
  const [debouncedDocsSearch, setDebouncedDocsSearch] = useState("");
  const [docsPage, setDocsPage] = useState(1);
  const [docsTotal, setDocsTotal] = useState(0);
  const [isDocsLoading, setIsDocsLoading] = useState(false);
  
  const firstInputRef = useRef<string | null>(null);

  const stream = useStreamContext();
  const messages = stream.messages;
  const isLoading = stream.isLoading;
  const filteredMessages = useMemo(
    () =>
      messages.filter((m) => !m.id?.startsWith(DO_NOT_RENDER_ID_PREFIX)),
    [messages],
  );
  const visibleMessages = useMemo(() => {
    const displayMessages: Message[] = [];
    let index = 0;
    while (index < filteredMessages.length) {
      const current = filteredMessages[index];
      if (current.type === "human") {
        displayMessages.push(current);
        index += 1;
        continue;
      }
      const segmentStart = index;
      while (
        index < filteredMessages.length &&
        filteredMessages[index].type !== "human"
      ) {
        index += 1;
      }
      const segment = filteredMessages.slice(segmentStart, index);
      let finalAnswerIndex = -1;
      for (let i = segment.length - 1; i >= 0; i -= 1) {
        const segmentMessage = segment[i];
        if (segmentMessage.type !== "ai") continue;
        const text = getContentString(segmentMessage.content).trim();
        if (text.length > 0 && !isLikelyNodeResponse(text)) {
          finalAnswerIndex = i;
          break;
        }
      }
      if (finalAnswerIndex === -1) {
        for (let i = segment.length - 1; i >= 0; i -= 1) {
          const segmentMessage = segment[i];
          if (segmentMessage.type !== "ai") continue;
          const text = getContentString(segmentMessage.content).trim();
          if (text.length > 0) {
            finalAnswerIndex = i;
            break;
          }
        }
      }
      segment.forEach((segmentMessage, segmentIndex) => {
        if (segmentMessage.type !== "ai") {
          displayMessages.push(segmentMessage);
          return;
        }
        const text = getContentString(segmentMessage.content).trim();
        const hasContent = text.length > 0;

        if (hasContent && segmentIndex !== finalAnswerIndex) {
          return;
        }
        displayMessages.push(segmentMessage);
      });
    }
    return displayMessages;
  }, [filteredMessages]);
  const lastHumanIndex = useMemo(() => {
    for (let i = visibleMessages.length - 1; i >= 0; i -= 1) {
      if (visibleMessages[i].type === "human") {
        return i;
      }
    }
    return -1;
  }, [visibleMessages]);
  const currentThreadStatus = useMemo(() => {
    if (!threadId) return undefined;
    return threads.find((thread) => thread.thread_id === threadId)?.status;
  }, [threadId, threads]);
  const selectedDocIds = useMemo(() => Object.keys(selectedDocs), [selectedDocs]);
  const selectedDocEntries = useMemo(
    () => Object.entries(selectedDocs),
    [selectedDocs],
  );
  const selectedDocNames = useMemo(
    () => Object.values(selectedDocs),
    [selectedDocs],
  );
  const docsTotalPages = useMemo(
    () => Math.max(1, Math.ceil(docsTotal / DOCS_PAGE_SIZE)),
    [docsTotal],
  );

  const lastError = useRef<string | undefined>(undefined);
  const { user } = useAuthContext();
  const userRole = user?.role ?? user?.roles?.[0]?.name ?? user?.metadata?.role;
  const isAdmin = userRole === "admin";
  const setThreadId = (id: string | null) => {
    if (id === threadId) return;
    _setThreadId(id);

    closeArtifact();
  };

  const handleCancel = useCallback(async () => {
    const runId = stream.runId;
    if (!threadId || !runId) {
      stream.stop();
      return;
    }
    setShowContinueAfterCancel(false);
    const cancelled = await cancelRun(threadId, runId);
    stream.stop();
    if (!cancelled) {
      toast.error("Failed to cancel generation. Please try again.");
      return;
    }
    setShowContinueAfterCancel(true);
  }, [cancelRun, stream, threadId]);

  useEffect(() => {
    if (!stream.error) {
      lastError.current = undefined;
      return;
    }
    try {
      const message = (stream.error as any).message;
      if (!message || lastError.current === message) {
        return;
      }

      lastError.current = message;
      toast.error("An error occurred. Please try again.", {
        description: (
          <p>
            <strong>Error:</strong> <code>{message}</code>
          </p>
        ),
        richColors: true,
        closeButton: true,
      });
    } catch {
      // no-op
    }
  }, [stream.error]);

  useEffect(() => {
    setShowContinueAfterCancel(false);
  }, [threadId]);

  const prevMessageLength = useRef(0);
  useEffect(() => {
    if (
      messages.length !== prevMessageLength.current &&
      messages?.length &&
      messages[messages.length - 1].type === "ai" &&
      !isLikelyNodeResponse(
        getContentString(messages[messages.length - 1].content).trim(),
      )
    ) {
      setFirstTokenReceived(true);
    }

    prevMessageLength.current = messages.length;
  }, [messages]);

  const loadDocuments = useCallback(async () => {
    if (!docsModalOpen) return;
    setIsDocsLoading(true);
    try {
      const response = (await ingestionApi.fetch({
        limit: DOCS_PAGE_SIZE,
        offset: (docsPage - 1) * DOCS_PAGE_SIZE,
        search: debouncedDocsSearch.trim() || undefined,
        sort: "created_at",
        order: "desc",
      })) as
        | { items?: IngestionDocApiItem[]; total?: number }
        | IngestionDocApiItem[];

      const items = Array.isArray(response)
        ? response
        : Array.isArray(response.items)
          ? response.items
          : [];
      const total = Array.isArray(response)
        ? response.length
        : typeof response.total === "number"
          ? response.total
          : items.length;

      setAvailableDocs(
        items.map((item) => ({
          id: item.id,
          name: item.file_name || item.source_url || "Untitled document",
        })),
      );
      setDocsTotal(total);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to load documents.",
      );
      setAvailableDocs([]);
      setDocsTotal(0);
    } finally {
      setIsDocsLoading(false);
    }
  }, [debouncedDocsSearch, docsModalOpen, docsPage]);

  const handleToggleDocSelection = useCallback((doc: SelectableDoc) => {
    setSelectedDocs((prev) => {
      if (prev[doc.id]) {
        const next = { ...prev };
        delete next[doc.id];
        return next;
      }
      return {
        ...prev,
        [doc.id]: doc.name,
      };
    });
  }, []);

  const handleRemoveSelectedDoc = useCallback((docId: string) => {
    setSelectedDocs((prev) => {
      if (!prev[docId]) return prev;
      const next = { ...prev };
      delete next[docId];
      return next;
    });
  }, []);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if ((input.trim().length === 0 && contentBlocks.length === 0) || isLoading)
      return;

    if (!threadId) {
      firstInputRef.current = input.trim() || "New conversation";
    }

    setShowContinueAfterCancel(false);

    setFirstTokenReceived(false);

    const newHumanMessage: Message = {
      id: uuidv4(),
      type: "human",
      content: [
        ...(input.trim().length > 0 ? [{ type: "text", text: input }] : []),
        ...contentBlocks,
      ] as Message["content"],
    };

    const toolMessages = ensureToolCallsHaveResponses(stream.messages);

    try {
      stream.submit(
        { messages: [...toolMessages, newHumanMessage] },
        {
          streamMode: ["messages"],
          optimisticValues: (prev) => ({
            ...prev,
            messages: [
              ...(prev.messages ?? []),
              ...toolMessages,
              newHumanMessage,
            ],
          }),
          config: {
            configurable: {
              user_id: user?.id || "default",
              query_model: selectedModel,
              response_model: selectedModel,
              selected_document_ids: selectedDocIds,
            },
          },
          onDisconnect: "continue",
        },
      );

      setInput("");
      setContentBlocks([]);
    } catch (error: any) {
      if (
        error?.error?.type === "overloaded_error" ||
        error?.message?.includes("Overloaded")
      ) {
        toast.error("Server temporarily overloaded", {
          description:
            "The AI server is busy. Please try again in a moment. Your credit has been refunded.",
          duration: 6000,
        });
      } else {
        toast.error("Request failed", {
          description:
            "There was an error processing your message. Your credit has been refunded.",
          duration: 5000,
        });
      }

      console.error("Submit error:", error);
    }
  };

  const handleRegenerate = async (
    parentCheckpoint: Checkpoint | null | undefined,
  ) => {
    prevMessageLength.current = prevMessageLength.current - 1;
    setFirstTokenReceived(false);

    try {
      stream.submit(undefined, {
        checkpoint: parentCheckpoint,
        streamMode: ["messages"],
        onDisconnect: "continue",
        config: {
          configurable: {
            user_id: user?.id || "default",
            query_model: selectedModel,
            response_model: selectedModel,
            selected_document_ids: selectedDocIds,
          },
        },
      });
    } catch (error: any) {
      if (
        error?.error?.type === "overloaded_error" ||
        error?.message?.includes("Overloaded")
      ) {
        toast.error("Server temporarily overloaded", {
          description:
            "The AI server is busy. Please try again in a moment. Your credit has been refunded.",
          duration: 6000,
        });
      } else {
        toast.error("Regeneration failed", {
          description:
            "There was an error regenerating the message. Your credit has been refunded.",
          duration: 5000,
        });
      }

      console.error("Regenerate error:", error);
    }
  };

  const chatStarted = !!threadId || !!messages.length;
  const hasNoAIOrToolMessages = !messages.find(
    (m) => m.type === "ai" || m.type === "tool",
  );
  const showMobileDrawer = hasMounted && !isLargeScreen;
  const isMobileDrawerOpen = showMobileDrawer && !!chatHistoryOpen;

  useEffect(() => {
    setHasMounted(true);
  }, []);

  useEffect(() => {
    if (typeof document === "undefined") return;
    if (!isMobileDrawerOpen) {
      document.body.style.overflow = "";
      return;
    }
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = "";
    };
  }, [isMobileDrawerOpen]);

  useEffect(() => {
    if (!isMobileDrawerOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setChatHistoryOpen(false);
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [isMobileDrawerOpen, setChatHistoryOpen]);

  useEffect(() => {
    const handle = window.setTimeout(() => {
      setDebouncedDocsSearch(docsSearch);
    }, 300);
    return () => window.clearTimeout(handle);
  }, [docsSearch]);

  useEffect(() => {
    setDocsPage(1);
  }, [debouncedDocsSearch]);

  useEffect(() => {
    if (docsPage > docsTotalPages) {
      setDocsPage(docsTotalPages);
    }
  }, [docsPage, docsTotalPages]);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  useEffect(() => {
    if (threadId && firstInputRef.current) {
      const title = firstInputRef.current;
      firstInputRef.current = null;
      if (user?.id) {
        updateThreadMetadata(threadId, user.id, { title }).catch(console.error);
      }
    }
  }, [threadId, user?.id, updateThreadMetadata]);

  return (
    <div className="flex h-screen w-full overflow-hidden" style={{ backgroundColor: "var(--chat-main)" }}>
      {/* ── Desktop sidebar ── */}
      <div className="relative hidden lg:flex">
        <motion.div
          className="absolute z-20 h-full overflow-hidden"
          style={{
            width: 280,
            backgroundColor: "var(--chat-sidebar)",
            borderRight: "1px solid var(--chat-border)",
          }}
          animate={
            isLargeScreen
              ? { x: chatHistoryOpen ? 0 : -280 }
              : { x: chatHistoryOpen ? 0 : -280 }
          }
          initial={{ x: -280 }}
          transition={
            isLargeScreen
              ? { type: "spring", stiffness: 300, damping: 30 }
              : { duration: 0 }
          }
        >
          <div
            className="relative h-full"
            style={{ width: 280 }}
          >
            <ThreadHistory />
          </div>
        </motion.div>
      </div>

      {/* ── Mobile drawer ── */}
      {showMobileDrawer ? (
        <>
          {isMobileDrawerOpen ? (
            <div
              className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm"
              onClick={() => setChatHistoryOpen(false)}
            />
          ) : null}
          <div
            className={cn(
              "fixed inset-y-0 left-0 z-50 w-[85vw] max-w-[300px] shadow-2xl transition-transform duration-300 ease-out",
              isMobileDrawerOpen ? "translate-x-0" : "-translate-x-full",
            )}
            style={{ backgroundColor: "var(--chat-sidebar)" }}
          >
            {isMobileDrawerOpen ? (
              <ThreadHistory onThreadClick={() => setChatHistoryOpen(false)} />
            ) : null}
          </div>
        </>
      ) : null}

      {/* ── Main content area ── */}
      <div
        className={cn(
          "grid w-full grid-cols-[1fr_0fr] transition-all duration-500",
          artifactOpen && "grid-cols-[3fr_2fr]",
        )}
      >
        <motion.div
          className={cn(
            "relative flex min-w-0 flex-1 flex-col overflow-hidden",
            !chatStarted && "grid-rows-[1fr]",
          )}
          layout={isLargeScreen}
          animate={{
            marginLeft: chatHistoryOpen ? (isLargeScreen ? 280 : 0) : 0,
            width: chatHistoryOpen
              ? isLargeScreen
                ? "calc(100% - 280px)"
                : "100%"
              : "100%",
          }}
          transition={
            isLargeScreen
              ? { type: "spring", stiffness: 300, damping: 30 }
              : { duration: 0 }
          }
        >
          {/* ── Top header bar ── */}
          <div
            className="sticky top-0 z-20"
            style={{
              backgroundColor: "var(--chat-main)",
              borderBottom: "1px solid var(--chat-border)",
            }}
          >
            <div
              className={cn(
                "flex h-[52px] w-full items-center gap-2 px-3 sm:px-4",
                chatHistoryOpen || !isLargeScreen
                  ? "mx-auto max-w-7xl"
                  : "mx-0 max-w-none",
              )}
            >
              {/* Left cluster: sidebar toggle + logo */}
              <div className="flex min-w-0 items-center gap-2">
                {(!chatHistoryOpen || !isLargeScreen) && (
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
                )}
                <button
                  type="button"
                  className="flex h-9 items-center gap-2 rounded-lg px-2 py-1.5 transition-colors hover:bg-[var(--chat-surface-hover)]"
                  onClick={() => setThreadId(null)}
                >
                  <KnowledgeLogoSVG
                    width={22}
                    height={22}
                  />
                  <span
                    className="hidden truncate text-sm font-semibold tracking-tight sm:inline"
                    style={{ color: "var(--chat-text-primary)" }}
                  >
                    Knowledge AI
                  </span>
                </button>
                {isAdmin ? (
                  <div className="ml-1 flex items-center gap-0.5">
                    <Link
                      href="/admin"
                      className="rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors hover:bg-[var(--chat-surface-hover)]"
                      style={{ color: "var(--chat-text-secondary)" }}
                    >
                      Admin
                    </Link>
                    <Link
                      href="/ingestion"
                      className="rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors hover:bg-[var(--chat-surface-hover)]"
                      style={{ color: "var(--chat-text-secondary)" }}
                    >
                      Ingestion
                    </Link>
                  </div>
                ) : null}
              </div>

              {/* Spacer */}
              <div className="flex-1" />

              {/* Right cluster: theme toggle + new thread button */}
              <div className="flex items-center justify-end gap-1">
                <ThemeToggle />
                <TooltipIconButton
                  size="lg"
                  className="h-8 w-8 p-0 text-[var(--chat-text-secondary)] hover:bg-[var(--chat-surface-hover)] hover:text-[var(--chat-text-primary)]"
                  tooltip="New thread"
                  variant="ghost"
                  onClick={() => setThreadId(null)}
                >
                  <SquarePen className="size-[18px]" />
                </TooltipIconButton>
              </div>
            </div>
          </div>

          {/* ── Messages area ── */}
          <StickToBottom className="relative flex-1 overflow-hidden">
            <StickyToBottomContent
              className={cn(
                "chat-scrollbar absolute inset-0 overflow-y-scroll transition-all duration-500",
                !chatStarted && "flex flex-col justify-center",
                chatStarted && "grid grid-rows-[1fr_auto]",
              )}
              contentClassName={cn(
                "max-w-3xl mx-auto flex flex-col gap-6 w-full px-4",
                chatStarted ? "pt-8 pb-32" : "hidden"
              )}
              content={
                <>
                  {visibleMessages.map((message, index) =>
                    message.type === "human" ? (
                      <HumanMessage
                        key={message.id || `${message.type}-${index}`}
                        message={message}
                        isLoading={isLoading}
                        isLastHuman={index === lastHumanIndex}
                        isLastMessageOverall={index === visibleMessages.length - 1}
                        forceContinue={showContinueAfterCancel}
                        threadStatus={currentThreadStatus}
                        selectedDocumentIds={selectedDocIds}
                      />
                    ) : (
                      <AssistantMessage
                        key={message.id || `${message.type}-${index}`}
                        message={message}
                        isLoading={isLoading}
                        handleRegenerate={handleRegenerate}
                        hideToolCalls={hideToolCalls ?? false}
                      />
                    ),
                  )}
                  {hasNoAIOrToolMessages && !!stream.interrupt && (
                    <AssistantMessage
                      key="interrupt-msg"
                      message={undefined}
                      isLoading={isLoading}
                      handleRegenerate={handleRegenerate}
                      hideToolCalls={hideToolCalls ?? false}
                    />
                  )}
                  {isLoading && !firstTokenReceived && (
                    <AssistantMessageLoading />
                  )}
                </>
              }
              footer={
                <div className={cn(
                  "z-20 w-full px-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] pb-[env(safe-area-inset-bottom)] sm:px-0 sm:pr-0 transition-opacity",
                  chatStarted ? "sticky bottom-0" : ""
                )}>
                  {/* --- Gradient background to hide messages scrolling past --- */}
                  {chatStarted && (
                    <div
                      className="absolute inset-x-0 bottom-0 pointer-events-none"
                      style={{
                        height: "200%",
                        background: "linear-gradient(to top, var(--chat-main) 30%, transparent 100%)"
                      }}
                    />
                  )}

                  <div className="relative flex flex-col items-center gap-8 px-4 sm:px-0">
                    {/* ── Welcome screen ── */}
                    {!chatStarted && (
                      <div className="flex flex-col items-center gap-6">
                        <KnowledgeLogoSVG className="h-14 w-auto" />
                        <h1
                          className="text-3xl font-bold tracking-tight sm:text-4xl"
                          style={{ color: "var(--chat-text-primary)" }}
                        >
                          How can I help you?
                        </h1>
                      </div>
                    )}

                    {chatStarted && <ScrollToBottom className="animate-in fade-in-0 zoom-in-95 absolute bottom-full left-1/2 mb-4 -translate-x-1/2" />}

                    {/* ── Input area ── */}
                    <div
                      ref={dropRef}
                      className={cn(
                        "chat-input-glow relative z-10 w-full max-w-3xl rounded-2xl transition-all",
                        chatStarted ? "mb-8 mx-auto" : "mb-0 mx-auto",
                        dragOver
                          ? "ring-2 ring-[var(--chat-accent)] ring-offset-0"
                          : "",
                      )}
                      style={{
                        backgroundColor: "var(--chat-surface)",
                        boxShadow: !chatStarted ? "0 10px 40px -10px rgba(0,0,0,0.15)" : undefined,
                      }}
                    >
                      <form
                        onSubmit={handleSubmit}
                        className="mx-auto grid max-w-3xl grid-rows-[1fr_auto] gap-0"
                      >
                        <ContentBlocksPreview
                          blocks={contentBlocks}
                          onRemove={removeBlock}
                        />
                        <textarea
                          value={input}
                          onChange={(e) => setInput(e.target.value)}
                          onPaste={handlePaste}
                          onKeyDown={(e) => {
                            if (
                              e.key === "Enter" &&
                              !e.shiftKey &&
                              !e.metaKey &&
                              !e.nativeEvent.isComposing
                            ) {
                              e.preventDefault();
                              const el = e.target as HTMLElement | undefined;
                              const form = el?.closest("form");
                              form?.requestSubmit();
                            }
                          }}
                          placeholder="Message Knowledge AI..."
                          className="field-sizing-content resize-none border-none bg-transparent p-4 pb-2 shadow-none ring-0 outline-none focus:ring-0 focus:outline-none"
                          style={{
                            color: "var(--chat-text-primary)",
                            caretColor: "var(--chat-accent)",
                          }}
                        />

                        <div className="flex flex-wrap items-center gap-2 p-2.5 pt-2 sm:flex-nowrap sm:gap-2.5 sm:pt-3">
                          <div className="flex max-w-full items-center gap-2 overflow-x-auto pr-1 sm:min-w-0 sm:flex-1">
                            <button
                              type="button"
                              onClick={() => setDocsModalOpen(true)}
                              className="flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition-colors sm:gap-2 sm:text-sm"
                              style={{
                                border: "1px solid var(--chat-border-strong)",
                                color: "var(--chat-text-secondary)",
                                backgroundColor: "transparent",
                              }}
                            >
                              <Plus className="size-4" style={{ color: "var(--chat-text-tertiary)" }} />
                              <span className="whitespace-nowrap">
                                Select files
                              </span>
                              {selectedDocEntries.length > 0 ? (
                                <span
                                  className="rounded-full px-1.5 py-0.5 text-xs"
                                  style={{
                                    backgroundColor: "var(--chat-accent-soft)",
                                    color: "var(--chat-accent)",
                                  }}
                                >
                                  {selectedDocEntries.length}
                                </span>
                              ) : null}
                            </button>
                            {selectedDocEntries.length > 0 ? (
                              isLargeScreen ? (
                                <div className="flex max-w-[240px] items-center gap-2">
                                  <div className="relative max-w-[180px]">
                                    <span
                                      className="block truncate rounded-full px-2.5 py-1 pr-6 text-xs"
                                      style={{
                                        backgroundColor: "var(--chat-surface-hover)",
                                        color: "var(--chat-text-secondary)",
                                      }}
                                    >
                                      {selectedDocEntries[0][1]}
                                    </span>
                                    <button
                                      type="button"
                                      onClick={() =>
                                        handleRemoveSelectedDoc(selectedDocEntries[0][0])
                                      }
                                      className="absolute top-0.5 right-1 rounded-full transition-colors"
                                      style={{ color: "var(--chat-text-tertiary)" }}
                                      aria-label="Deselect document"
                                    >
                                      <XIcon className="size-3" />
                                    </button>
                                  </div>
                                  {selectedDocNames.length > 1 ? (
                                    <button
                                      type="button"
                                      onClick={() => setSelectedDocsModalOpen(true)}
                                      className="rounded-full px-2 py-1 text-xs transition-colors"
                                      style={{
                                        border: "1px solid var(--chat-border)",
                                        color: "var(--chat-text-tertiary)",
                                      }}
                                    >
                                      +{selectedDocNames.length - 1} more
                                    </button>
                                  ) : null}
                                </div>
                              ) : (
                                <TooltipIconButton
                                  tooltip="View Selected"
                                  side="top"
                                  onClick={() => setSelectedDocsModalOpen(true)}
                                  className="shrink-0 rounded-full border-[var(--chat-border)] text-[var(--chat-text-secondary)] hover:bg-[var(--chat-surface-hover)]"
                                >
                                  <Eye className="size-4" />
                                </TooltipIconButton>
                              )
                            ) : null}
                          </div>
                          <input
                            id="file-input"
                            type="file"
                            onChange={handleFileUpload}
                            multiple
                            accept="image/jpeg,image/png,image/gif,image/webp,application/pdf"
                            className="hidden"
                          />
                          <div className="ml-auto shrink-0">
                            {stream.isLoading ? (
                              <button
                                type="button"
                                key="stop"
                                onClick={handleCancel}
                                className="flex h-9 items-center gap-2 rounded-lg px-3.5 text-sm font-medium transition-colors"
                                style={{
                                  backgroundColor: "var(--chat-surface-hover)",
                                  color: "var(--chat-text-secondary)",
                                  border: "1px solid var(--chat-border-strong)",
                                }}
                              >
                                <Square className="h-3.5 w-3.5 fill-current" />
                                Stop
                              </button>
                            ) : (
                              <button
                                type="submit"
                                className="flex h-9 w-9 items-center justify-center rounded-lg transition-all duration-200 disabled:opacity-30 disabled:cursor-not-allowed"
                                style={{
                                  backgroundColor: (input.trim() || contentBlocks.length > 0)
                                    ? "var(--chat-accent)"
                                    : "var(--chat-surface-hover)",
                                  color: (input.trim() || contentBlocks.length > 0)
                                    ? "white"
                                    : "var(--chat-text-tertiary)",
                                }}
                                disabled={
                                  isLoading ||
                                  (!input.trim() && contentBlocks.length === 0)
                                }
                              >
                                <Send className="h-4 w-4" />
                              </button>
                            )}
                          </div>
                        </div>
                      </form>
                    </div>

                    {/* ── Documents selection modal ── */}
                    <Dialog
                      open={docsModalOpen}
                      onOpenChange={setDocsModalOpen}
                    >
                      <DialogContent
                        className="max-w-2xl"
                        style={{
                          backgroundColor: "var(--chat-surface)",
                          borderColor: "var(--chat-border-strong)",
                          color: "var(--chat-text-primary)",
                        }}
                      >
                        <DialogHeader>
                          <DialogTitle style={{ color: "var(--chat-text-primary)" }}>
                            Select documents
                          </DialogTitle>
                          <DialogDescription style={{ color: "var(--chat-text-tertiary)" }}>
                            Pick one or more documents to use in this chat.
                          </DialogDescription>
                        </DialogHeader>
                        <div className="space-y-3">
                          <Input
                            placeholder="Search documents"
                            value={docsSearch}
                            onChange={(event) => setDocsSearch(event.target.value)}
                            className="border-[var(--chat-border-strong)] bg-[var(--chat-main)] text-[var(--chat-text-primary)] placeholder:text-[var(--chat-text-tertiary)] focus-visible:ring-1 focus-visible:ring-[var(--chat-accent)]"
                          />
                          <div className="chat-scrollbar max-h-[360px] space-y-2 overflow-y-auto pr-1">
                            {isDocsLoading ? (
                              <p style={{ color: "var(--chat-text-tertiary)" }} className="text-sm">
                                Loading documents...
                              </p>
                            ) : availableDocs.length === 0 ? (
                              <p style={{ color: "var(--chat-text-tertiary)" }} className="text-sm">
                                No documents found.
                              </p>
                            ) : (
                              availableDocs.map((doc) => (
                                <label
                                  key={doc.id}
                                  className="flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 transition-colors hover:bg-[var(--chat-surface-hover)]"
                                  style={{
                                    border: "1px solid var(--chat-border)",
                                  }}
                                >
                                  <input
                                    type="checkbox"
                                    checked={!!selectedDocs[doc.id]}
                                    onChange={() => handleToggleDocSelection(doc)}
                                    className="h-4 w-4 rounded"
                                    style={{ accentColor: "var(--chat-accent)" }}
                                  />
                                  <span
                                    className="truncate text-sm"
                                    style={{ color: "var(--chat-text-primary)" }}
                                  >
                                    {doc.name}
                                  </span>
                                </label>
                              ))
                            )}
                          </div>
                          <div className="flex items-center justify-between">
                            <p className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>
                              Page {docsPage} of {docsTotalPages}
                            </p>
                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                className="rounded-md px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-40"
                                style={{
                                  border: "1px solid var(--chat-border-strong)",
                                  color: "var(--chat-text-secondary)",
                                  backgroundColor: "transparent",
                                }}
                                disabled={docsPage <= 1 || isDocsLoading}
                                onClick={() => setDocsPage((prev) => prev - 1)}
                              >
                                Previous
                              </button>
                              <button
                                type="button"
                                className="rounded-md px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-40"
                                style={{
                                  border: "1px solid var(--chat-border-strong)",
                                  color: "var(--chat-text-secondary)",
                                  backgroundColor: "transparent",
                                }}
                                disabled={docsPage >= docsTotalPages || isDocsLoading}
                                onClick={() => setDocsPage((prev) => prev + 1)}
                              >
                                Next
                              </button>
                            </div>
                          </div>
                        </div>
                      </DialogContent>
                    </Dialog>

                    {/* ── Selected docs modal ── */}
                    <Dialog
                      open={selectedDocsModalOpen}
                      onOpenChange={setSelectedDocsModalOpen}
                    >
                      <DialogContent
                        className="max-w-lg"
                        style={{
                          backgroundColor: "var(--chat-surface)",
                          borderColor: "var(--chat-border-strong)",
                          color: "var(--chat-text-primary)",
                        }}
                      >
                        <DialogHeader>
                          <DialogTitle style={{ color: "var(--chat-text-primary)" }}>
                            Selected documents
                          </DialogTitle>
                          <DialogDescription style={{ color: "var(--chat-text-tertiary)" }}>
                            These documents are currently selected.
                          </DialogDescription>
                        </DialogHeader>
                        <div className="chat-scrollbar max-h-[320px] space-y-2 overflow-y-auto pr-1">
                          {selectedDocEntries.length === 0 ? (
                            <p className="text-sm" style={{ color: "var(--chat-text-tertiary)" }}>
                              No documents selected.
                            </p>
                          ) : (
                            selectedDocEntries.map(([docId, name]) => (
                              <div
                                key={docId}
                                className="flex items-center justify-between gap-3 rounded-lg px-3 py-2.5 text-sm"
                                style={{
                                  border: "1px solid var(--chat-border)",
                                }}
                              >
                                <span
                                  className="truncate"
                                  style={{ color: "var(--chat-text-primary)" }}
                                >
                                  {name}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => handleRemoveSelectedDoc(docId)}
                                  className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs transition-colors hover:bg-[var(--chat-danger-soft)]"
                                  style={{
                                    border: "1px solid var(--chat-border)",
                                    color: "var(--chat-text-tertiary)",
                                  }}
                                >
                                  <XIcon className="size-3.5" />
                                  Remove
                                </button>
                              </div>
                            ))
                          )}
                        </div>
                      </DialogContent>
                    </Dialog>
                  </div>
                </div>
              }
            />
          </StickToBottom>
        </motion.div>

        {/* ── Artifact panel ── */}
        <div
          className="relative flex flex-col"
          style={{ borderLeft: "1px solid var(--chat-border)" }}
        >
          <div
            className="absolute inset-0 flex min-w-[30vw] flex-col"
            style={{ backgroundColor: "var(--chat-main)" }}
          >
            <div
              className="grid grid-cols-[1fr_auto] items-center p-4"
              style={{ borderBottom: "1px solid var(--chat-border)" }}
            >
              <ArtifactTitle
                className="truncate overflow-hidden"
                style={{ color: "var(--chat-text-primary)" }}
              />
              <button
                onClick={closeArtifact}
                className="cursor-pointer rounded-md p-1 transition-colors hover:bg-[var(--chat-surface-hover)]"
              >
                <XIcon className="size-5" style={{ color: "var(--chat-text-secondary)" }} />
              </button>
            </div>
            <ArtifactContent className="relative flex-grow" />
          </div>
        </div>
      </div>
    </div>
  );
}
