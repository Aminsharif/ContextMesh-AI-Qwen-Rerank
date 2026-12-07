"use client"
import React, {
  createContext,
  useContext,
  ReactNode,
  useState,
  useEffect,
  useCallback,
  useMemo,
  useRef,
} from "react";
import { useStream } from "@langchain/langgraph-sdk/react";
import { type AIMessage, type Message, type Thread } from "@langchain/langgraph-sdk";
import {
  uiMessageReducer,
  type UIMessage,
  type RemoveUIMessage,
} from "@langchain/langgraph-sdk/react-ui";
import { useQueryState } from "nuqs";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { PasswordInput } from "@/components/ui/password-input";
import { getApiKey } from "@/lib/api-key";
import {
  llmConfigurationApi,
  llmModelsApi,
  llmProvidersApi,
  llmSettingsApi,
} from "@/lib/api";
import { useThreads } from "./Thread";
import { toast } from "sonner";
import { useAuthContext } from "@/providers/Auth";
import { authenticatedFetch } from "@/lib/auth/authService";
import { getApiUrl } from "@/lib/utils";
import { v4 as uuidv4 } from "uuid";

export type StateType = {
  messages: Message[];
  ui?: UIMessage[];
  retrieved_docs?: any[];
  active_node?: string;
  retrieved_count?: number;
  reranked_count?: number;
  rerank_processed_count?: number;
  rerank_total_count?: number;
  rerank_current_index?: number;
  generated_query_count?: number;
  query_generation_total?: number;
  retrieval_phase?: string;
  retrieval_query_index?: number;
  retrieval_query_total?: number;
};

type PipelineProgressEvent = {
  event: "pipeline_progress";
  active_node?: string;
  retrieved_count?: number;
  reranked_count?: number;
  rerank_processed_count?: number;
  rerank_total_count?: number;
  rerank_current_index?: number;
  generated_query_count?: number;
  query_generation_total?: number;
  retrieval_phase?: string;
  retrieval_query_index?: number;
  retrieval_query_total?: number;
};

const useTypedStream = useStream<
  StateType,
  {
    UpdateType: {
      messages?: Message[] | Message | string;
      ui?: (UIMessage | RemoveUIMessage)[] | UIMessage | RemoveUIMessage;
      active_node?: string;
      retrieved_count?: number;
      reranked_count?: number;
      rerank_processed_count?: number;
      rerank_total_count?: number;
      generated_query_count?: number;
      query_generation_total?: number;
      retrieval_phase?: string;
      retrieval_query_index?: number;
      retrieval_query_total?: number;
    };
    CustomEventType: UIMessage | RemoveUIMessage | PipelineProgressEvent;
  }
>;

type StreamContextType = ReturnType<typeof useTypedStream> & {
  runId?: string;
};
const StreamContext = createContext<StreamContextType | undefined>(undefined);

/** Delay before re-fetching thread list after a new thread is created. */
const THREAD_SYNC_DELAY_MS = 4000;
/** Timeout for graph health-check requests. */
const GRAPH_STATUS_TIMEOUT_MS = 10_000;

async function sleep(ms = THREAD_SYNC_DELAY_MS): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function checkGraphStatus(
  apiUrl: string,
  apiKey: string | null,
): Promise<boolean> {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), GRAPH_STATUS_TIMEOUT_MS);
    const res = await authenticatedFetch(`${apiUrl}/info`, {
      signal: controller.signal,
      ...(apiKey && {
        headers: {
          "X-Api-Key": apiKey,
        },
      }),
    });
    clearTimeout(timer);
    return res.ok;
  } catch {
    return false;
  }
}


type StreamRunState = {
  latestDocuments?: any[];
  runId?: string;
  pipelineMessageId?: string;
  pipelineSteps?: string[];
  activeNode?: string;
  retrievedCount?: number;
  rerankedCount?: number;
  rerankProcessedCount?: number;
  rerankTotalCount?: number;
  rerankCurrentIndex?: number;
  generatedQueryCount?: number;
  queryGenerationTotal?: number;
  retrievalPhase?: string;
  retrievalQueryIndex?: number;
  retrievalQueryTotal?: number;
};

const FINAL_NODE_NAMES = new Set([
  "generate",
  "generate_answer",
  "retrieve",
  "chat",
  "chat_only",
  "fallback",
  "fallback_answer",
  "respond",
]);

function normalizeNodeName(nodeName: string | undefined): string {
  return String(nodeName ?? "").trim().toLowerCase();
}

function isFinalNodeName(nodeName: string | undefined): boolean {
  const normalized = normalizeNodeName(nodeName);
  return FINAL_NODE_NAMES.has(normalized);
}

function toAgentStep(
  nodeName: string | undefined,
  counts: {
    retrievedCount?: number;
    rerankedCount?: number;
    rerankProcessedCount?: number;
    rerankTotalCount?: number;
    rerankCurrentIndex?: number;
    generatedQueryCount?: number;
    queryGenerationTotal?: number;
    retrievalPhase?: string;
    retrievalQueryIndex?: number;
    retrievalQueryTotal?: number;
  },
): string | null {
  const normalized = normalizeNodeName(nodeName);
  if (normalized === "route" || normalized === "route_query") {
    return "Planning next steps...";
  }
  if (normalized === "rewrite_question" || normalized === "rewrite") {
    return "rewriting question for retrieval..";
  }
  if (normalized === "generate_queries" || normalized === "generate_query") {
    const generated = counts.generatedQueryCount ?? 0;
    const total = counts.queryGenerationTotal ?? 3;
    return `generating queries..(${generated}/${total} done )`;
  }
  if (normalized === "retrieve" || normalized === "retrieve_documents") {
    const found = counts.retrievedCount ?? 0;
    const phase = counts.retrievalPhase ?? "searching";
    const queryIndex = counts.retrievalQueryIndex ?? 0;
    const queryTotal = counts.retrievalQueryTotal ?? counts.queryGenerationTotal ?? 0;
    if (phase === "preparing") {
      return "preparing retrieval..";
    }
    if (phase === "searching") {
      return `searching sources..(query ${queryIndex}/${queryTotal}, ${found} found )`;
    }
    if (phase === "searching_bm25") {
      return `searching keyword index..(query ${queryIndex}/${queryTotal})`;
    }
    if (phase === "merging") {
      return `merging retriever results..(query ${queryIndex}/${queryTotal})`;
    }
    if (phase === "query_complete") {
      return `query done..(${queryIndex}/${queryTotal} processed, ${found} found )`;
    }
    if (phase === "deduplicating") {
      return `deduplicating results..(${found} unique )`;
    }
    return `retrieve documents..(${found} found )`;
  }
  if (normalized === "rerank" || normalized === "rerank_documents") {
    const total = counts.rerankTotalCount ?? counts.retrievedCount ?? 0;
    const processed = counts.rerankProcessedCount ?? 0;
    const selected = counts.rerankedCount ?? 0;
    const current = counts.rerankCurrentIndex ?? 0;
    if (current > processed && current <= total) {
      return `checking relevance..(document ${current}/${total}, ${selected} selected )`;
    }
    return `ranking documents..(${selected} selected, ${processed}/${total} checked )`;
  }
  if (normalized === "generate" || normalized === "generate_answer") {
    return "Generating answer...";
  }
  if (normalized === "chat" || normalized === "chat_only") {
    return "Generating chat...";
  }
  if (normalized === "fallback" || normalized === "fallback_answer") {
    return "Generating fallback answer.";
  }
  return null;
}

function filterAssistantUntilFinalNode(
  messages: Message[],
  isLoading: boolean,
  activeNode: string | undefined,
): Message[] {
  if (!isLoading || isFinalNodeName(activeNode)) {
    return messages;
  }
  let lastHumanIndex = -1;
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].type === "human") {
      lastHumanIndex = i;
      break;
    }
  }
  if (lastHumanIndex === -1) {
    return messages.filter((message) => message.type !== "ai");
  }
  return messages.filter(
    (message, index) => !(message.type === "ai" && index > lastHumanIndex),
  );
}

function messageContentToText(message: Message): string {
  const { content } = message;
  if (typeof content === "string") {
    return content;
  }
  if (Array.isArray(content)) {
    const textParts = content
      .map((part) => {
        if (typeof part === "string") {
          return part;
        }
        if (part?.type === "text" && typeof part.text === "string") {
          return part.text;
        }
        return "";
      })
      .filter(Boolean);
    return textParts.join("\n");
  }
  return "";
}

function isSpecialToolMessage(message: Message): boolean {
  if (message.type === "tool") {
    const name = String(
      (message as Record<string, any>).name ?? "",
    ).toLowerCase();
    return (
      name === "route" ||
      name === "rewrite" ||
      name === "rewrite_question" ||
      name === "generate_queries" ||
      name === "generate_query" ||
      name === "retrieve" ||
      name === "rerank" ||
      name === "generate" ||
      name === "respond" ||
      name === "chat" ||
      name === "fallback" ||
      name.includes("generate_query") ||
      name.includes("generate_queries") ||
      name.includes("rewrite") ||
      name.includes("retrieve") ||
      name.includes("rerank")
    );
  }
  if (message.type !== "ai") return false;
  const toolCalls = (message as AIMessage).tool_calls || [];
  return toolCalls.some(
    (tc) =>
      tc.name === "progress" ||
      tc.name === "selected_documents" ||
      tc.name === "answer_header" ||
      tc.name === "generate_queries" ||
      tc.name === "generate_query" ||
      tc.name === "retrieve" ||
      tc.name === "grade" ||
      tc.name === "rerank" ||
      tc.name === "route" ||
      tc.name === "rewrite" ||
      tc.name === "rewrite_question" ||
      tc.name === "generate" ||
      tc.name === "respond" ||
      tc.name === "chat" ||
      tc.name === "fallback" ||
      tc.name === "pipeline_status",
  );
}

function isSelectedDocumentsMessage(message: Message): boolean {
  if (message.type !== "ai") return false;
  const toolCalls = (message as AIMessage).tool_calls || [];
  return toolCalls.some((tc) => tc.name === "selected_documents");
}

function isPipelineStatusMessage(message: Message): boolean {
  if (message.type !== "ai") return false;
  const toolCalls = (message as AIMessage).tool_calls || [];
  return toolCalls.some((tc) => tc.name === "pipeline_status");
}

function isPipelineProgressEvent(
  event: unknown,
): event is PipelineProgressEvent {
  if (!event || typeof event !== "object") return false;
  const payload = event as Record<string, unknown>;
  return payload.event === "pipeline_progress";
}

function addDocumentLinks(
  text: string,
  inputDocuments: Record<string, any>[],
): string {
  return text.replace(/\[(\d+)\]/g, (match, number) => {
    const index = Number.parseInt(number, 10);
    if (index >= 0 && index < inputDocuments.length) {
      const document = inputDocuments[index];
      if (document && document.metadata && document.metadata.source) {
        return `[[${number}]](${document.metadata.source})`;
      }
    }
    return match;
  });
}

const StreamSession = ({
  children,
  apiKey,
  apiUrl,
  assistantId,
}: {
  children: ReactNode;
  apiKey: string | null;
  apiUrl: string;
  assistantId: string;
}) => {
  const [threadId, setThreadId] = useQueryState("threadId");
  const { getThreads, setThreads, threads } = useThreads();
  const { session, isLoading: authLoading } = useAuthContext();
  const userId = session?.user?.id;
  
  const [messages, setMessagesState] = useState<Message[]>([]);

  const setMessages = useCallback((newMessages: Message[] | ((prev: Message[]) => Message[])) => {
    setMessagesState(prev => {
      const next = typeof newMessages === 'function' ? newMessages(prev) : newMessages;
      // Fast path: referential equality
      if (prev === next) return prev;
      return next;
    });
  }, []);
  
  const streamStateRef = useRef<StreamRunState | null>(null);
  const pendingThreadIdRef = useRef<string | null>(null);

  const syncThreadHistory = useCallback(
    async (id: string) => {
      if (!id) return;
      await sleep();
      const latestThreads = await getThreads();
      setThreads((prev) => {
        const merged = new Map<string, Thread>();
        latestThreads.forEach((thread) => {
          merged.set(thread.thread_id, thread);
        });
        prev.forEach((thread) => {
          if (!merged.has(thread.thread_id)) {
            merged.set(thread.thread_id, thread);
          }
        });
        return Array.from(merged.values());
      });
      if (pendingThreadIdRef.current === id) {
        pendingThreadIdRef.current = null;
      }
    },
    [getThreads, setThreads],
  );

  const createToolCallMessage = useCallback(
    (name: string, args: Record<string, any>): { id: string; message: AIMessage } => {
      const messageId = uuidv4();
      const message: AIMessage = {
        type: "ai",
        id: messageId,
        content: "",
        tool_calls: [
          {
            name,
            args,
          },
        ],
      };
      return { id: messageId, message };
    },
    [],
  );

  const buildMessagesFromThread = useCallback(
    (thread: Thread): Message[] => {
      if (!thread.values) return [];
      const threadValues = thread.values as Record<string, any>;
      const baseMessages = Array.isArray(threadValues.messages)
        ? (threadValues.messages as Message[])
        : [];

      // Single pass: preserve original order, skip internal tool/pipeline messages
      const actualMessages: Message[] = [];

      for (const msg of baseMessages) {
        if (msg.type === "human") {
          actualMessages.push(msg);
        } else if (msg.type === "ai") {
          // Skip internal pipeline/tool-call messages that the UI shouldn't display
          if (isPipelineStatusMessage(msg)) continue;
          if (isSpecialToolMessage(msg)) continue;
          actualMessages.push({ ...msg } as AIMessage);
        }
        // Skip "tool" type messages entirely — they are internal
      }

      return actualMessages;
    },
    [],
  );

  const handleUpdateEvent = useCallback(
    (data: Record<string, any> | undefined) => {
      if (!data) return;
      const streamState = streamStateRef.current;
      if (!streamState) return;

      const ensurePipelineStatus = (steps: string[]) => {
        if (streamState.pipelineMessageId) return;
        const { id, message } = createToolCallMessage("pipeline_status", {
          title: "Agent steps",
          steps,
          referenceCount: streamState.retrievedCount ?? 0,
        });
        streamState.pipelineMessageId = id;
        streamState.pipelineSteps = steps;
        setMessages((prev) => {
          const withoutPipeline = prev.filter(
            (item) => !isPipelineStatusMessage(item),
          );
          return [...withoutPipeline, message];
        });
      };

      const appendPipelineStep = (step: string) => {
        const currentStep = streamState.pipelineSteps?.[0];
        if (currentStep === step) return;
        const nextSteps = [step];
        if (!streamState.pipelineMessageId) {
          ensurePipelineStatus(nextSteps);
          return;
        }
        streamState.pipelineSteps = nextSteps;
        const messageId = streamState.pipelineMessageId;
        setMessages((prev) => {
          const idx = prev.findIndex((msg) => msg.id === messageId);
          if (idx === -1) return prev;
          const current = prev[idx] as AIMessage;
          const toolCalls = current.tool_calls || [];
          const updatedToolCalls = toolCalls.map((tc) =>
            tc.name === "pipeline_status"
              ? {
                  ...tc,
                  args: {
                    title: "Agent steps",
                    steps: nextSteps,
                    referenceCount: streamState.retrievedCount ?? 0,
                  },
                }
              : tc,
          );
          const updated: AIMessage = {
            ...current,
            tool_calls: updatedToolCalls,
          };
          const next = [...prev];
          next[idx] = updated;
          return next;
        });
      };

      for (const [node, update] of Object.entries(data)) {
        if (!update || typeof update !== "object") continue;
        const payload = update as Record<string, any>;
        const activeNode =
          typeof payload.active_node === "string" && payload.active_node.trim()
            ? payload.active_node
            : node;
        streamState.activeNode = activeNode;

        if (Array.isArray(payload.retrieved_docs)) {
          streamState.latestDocuments = payload.retrieved_docs;
          streamState.retrievedCount = payload.retrieved_docs.length;
        }

        if (typeof payload.retrieved_count === "number") {
          streamState.retrievedCount = payload.retrieved_count;
        }

        if (typeof payload.reranked_count === "number") {
          streamState.rerankedCount = payload.reranked_count;
        }
        if (typeof payload.rerank_processed_count === "number") {
          streamState.rerankProcessedCount = payload.rerank_processed_count;
        }
        if (typeof payload.rerank_total_count === "number") {
          streamState.rerankTotalCount = payload.rerank_total_count;
        }
        if (typeof payload.rerank_current_index === "number") {
          streamState.rerankCurrentIndex = payload.rerank_current_index;
        }
        if (typeof payload.generated_query_count === "number") {
          streamState.generatedQueryCount = payload.generated_query_count;
        }
        if (typeof payload.query_generation_total === "number") {
          streamState.queryGenerationTotal = payload.query_generation_total;
        }
        if (typeof payload.retrieval_phase === "string") {
          streamState.retrievalPhase = payload.retrieval_phase;
        }
        if (typeof payload.retrieval_query_index === "number") {
          streamState.retrievalQueryIndex = payload.retrieval_query_index;
        }
        if (typeof payload.retrieval_query_total === "number") {
          streamState.retrievalQueryTotal = payload.retrieval_query_total;
        }

        const step = toAgentStep(activeNode, {
          retrievedCount: streamState.retrievedCount,
          rerankedCount: streamState.rerankedCount,
          rerankProcessedCount: streamState.rerankProcessedCount,
          rerankTotalCount: streamState.rerankTotalCount,
          rerankCurrentIndex: streamState.rerankCurrentIndex,
          generatedQueryCount: streamState.generatedQueryCount,
          queryGenerationTotal: streamState.queryGenerationTotal,
          retrievalPhase: streamState.retrievalPhase,
          retrievalQueryIndex: streamState.retrievalQueryIndex,
          retrievalQueryTotal: streamState.retrievalQueryTotal,
        });
        if (step) {
          appendPipelineStep(step);
        }
      }
    },
    [createToolCallMessage, setMessages],
  );

  const createThreadFetch = useCallback(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      if (
        userId &&
        typeof input === "string" &&
        input.endsWith("/threads") &&
        init?.method === "POST"
      ) {
        let bodyObj: any = {};
        if (init.body && typeof init.body === "string") {
          try {
            bodyObj = JSON.parse(init.body);
          } catch {
            // Ignore malformed JSON bodies; fall back to an empty object.
          }
        }
        if (!bodyObj.metadata) {
          bodyObj.metadata = {};
        }
        bodyObj.metadata.user_id = userId;
        init = {
          ...init,
          body: JSON.stringify(bodyObj),
        };
      }
      return authenticatedFetch(input, init);
    },
    [userId],
  );

  const streamValue = useTypedStream({
    apiUrl,
    apiKey: apiKey ?? undefined,
    assistantId,
    threadId: threadId ?? null,
    
    callerOptions: {
      fetch: createThreadFetch,
    },
    onCustomEvent: (event, options) => {
      if (isPipelineProgressEvent(event)) {
        handleUpdateEvent({
          [event.active_node || "rerank_documents"]: {
            active_node: event.active_node || "rerank_documents",
            retrieved_count: event.retrieved_count,
            reranked_count: event.reranked_count,
            rerank_processed_count: event.rerank_processed_count,
            rerank_total_count: event.rerank_total_count,
            rerank_current_index: event.rerank_current_index,
            generated_query_count: event.generated_query_count,
            query_generation_total: event.query_generation_total,
            retrieval_phase: event.retrieval_phase,
            retrieval_query_index: event.retrieval_query_index,
            retrieval_query_total: event.retrieval_query_total,
          },
        });
        return;
      }
      options.mutate((prev) => {
        const ui = uiMessageReducer(prev.ui ?? [], event);
        return { ...prev, ui };
      });
    },
    onMetadataEvent: (meta) => {
      if (meta?.run_id && streamStateRef.current) {
        streamStateRef.current.runId = meta.run_id;
      }
    },
    
    onUpdateEvent: handleUpdateEvent,
    onFinish: (state) => {
      const currentState = streamStateRef.current;
      const targetThreadId = pendingThreadIdRef.current ?? threadId;
      setMessages((prev) =>
        prev.filter((message) => !isPipelineStatusMessage(message)),
      );
      streamStateRef.current = null;

      const stateValues = state?.values as Record<string, any> | undefined;
      const outputMessages = Array.isArray(stateValues?.messages)
        ? (stateValues?.messages as Message[])
        : [];
      const retrievedDocs = Array.isArray(stateValues?.retrieved_docs)
        ? (stateValues?.retrieved_docs as any[])
        : [];

      if (outputMessages.length) {
        // Find the last AI message with actual text content (skip tool-call-only messages)
        let finalMessage: Message | undefined;
        for (let i = outputMessages.length - 1; i >= 0; i--) {
          const msg = outputMessages[i];
          if (
            msg.type === "ai" &&
            !isSpecialToolMessage(msg) &&
            !isPipelineStatusMessage(msg)
          ) {
            const text = messageContentToText(msg);
            if (text.trim()) {
              finalMessage = msg;
              break;
            }
          }
        }

        if (finalMessage?.id) {
          setMessages((prev) => {
            const idx = prev.findIndex((msg) => msg.id === finalMessage!.id);
            if (idx === -1) return prev;

            // Use the STREAMED content (already visible to user) as the base,
            // falling back to graph state content if streamed is empty
            let baseText = messageContentToText(prev[idx]);
            if (!baseText.trim()) {
              baseText = messageContentToText(finalMessage!);
            }

            let contentWithLinks = baseText;
            const documentsToUse =
              currentState?.latestDocuments || retrievedDocs;
            if (documentsToUse.length && contentWithLinks.trim()) {
              contentWithLinks = addDocumentLinks(
                contentWithLinks,
                documentsToUse,
              );
            }

            // Only update if the content actually changed
            const existingContent = messageContentToText(prev[idx]);
            if (contentWithLinks === existingContent) {
              return prev;
            }

            const updated: AIMessage = {
              ...(prev[idx] as AIMessage),
              content: contentWithLinks,
            };

            const next = [...prev];
            next[idx] = updated;
            return next;
          });
        }
      }
      if (targetThreadId) {
        syncThreadHistory(targetThreadId).catch(() => {});
      }
    },
    onError: (_error) => {

      streamStateRef.current = null;
      toast.error("Streaming failed");
    },
    onThreadId: (id) => {
      pendingThreadIdRef.current = id;
      setThreadId(id);
      syncThreadHistory(id).catch(() => {});
    },
  });

  // Fixed thread loading effect
  const previousThreadIdRef = useRef<string | null>(null);
  const isLoadingMessagesRef = useRef(false);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!userId) return;
    const pendingThreadId = pendingThreadIdRef.current;
    if (!pendingThreadId) return;
    syncThreadHistory(pendingThreadId).catch(() => {});
  }, [syncThreadHistory, userId]);

  useEffect(() => {
    // Skip if threadId hasn't changed
    if (previousThreadIdRef.current === threadId) {
      return;
    }

    // Skip if still loading from stream
    if (streamValue.isLoading) {
      return;
    }

    // Skip if already loading messages
    if (isLoadingMessagesRef.current) {
      return;
    }

    const loadThreadMessages = async () => {
      isLoadingMessagesRef.current = true;

      try {
        // Clear messages if threadId is null
        if (!threadId) {
          if (isMountedRef.current) {
            setMessages([]);
            previousThreadIdRef.current = null;
          }
          return;
        }

        // Try to find thread in existing threads list first
        const selectedThread = threads.find(
          (thread) => thread.thread_id === threadId,
        );

        if (selectedThread?.values) {
          if (isMountedRef.current) {
            const threadMessages = buildMessagesFromThread(selectedThread);
            setMessages(threadMessages);
            previousThreadIdRef.current = threadId;
          }
          return;
        }

        // If not found, try to fetch from API
        try {
          const fullThread = await streamValue.client?.threads.get(threadId);
          if (isMountedRef.current && fullThread) {
            const threadMessages = buildMessagesFromThread(fullThread);
            setMessages(threadMessages);
            previousThreadIdRef.current = threadId;
          } else if (isMountedRef.current) {
            // Thread not found - clear messages
            setMessages([]);
            previousThreadIdRef.current = null;
            
            // Optionally show toast for invalid thread
            toast.error("Thread not found", {
              description: "The requested conversation could not be found.",
            });
          }
        } catch (error) {

          if (isMountedRef.current) {
            setMessages([]);
            previousThreadIdRef.current = null;
            
            // Clear invalid thread ID from URL
            if (threadId) {
              setThreadId(null);
            }
          }
        }
      } finally {
        if (isMountedRef.current) {
          isLoadingMessagesRef.current = false;
        }
      }
    };

    loadThreadMessages();
  }, [
    threadId,
    streamValue.isLoading,
    threads,
    buildMessagesFromThread,
    streamValue.client,
    setMessages,
    setThreadId,
  ]);

  // Fixed messages update effect
  useEffect(() => {
    const streamMessages = streamValue.messages ?? [];
    if (!streamMessages.length) return;

    setMessages((prev) => {
      const nonToolMessages = streamMessages.filter(
        (message) => !isSpecialToolMessage(message),
      );
      const baseMessages = filterAssistantUntilFinalNode(
        nonToolMessages,
        streamValue.isLoading,
        streamStateRef.current?.activeNode,
      );
      const lastHumanIndex = (() => {
        for (let i = baseMessages.length - 1; i >= 0; i -= 1) {
          if (baseMessages[i].type === "human") return i;
        }
        return -1;
      })();
      const preservedSynthetic = streamValue.isLoading
        ? prev.filter(
            (message) =>
              isSpecialToolMessage(message) &&
              !isSelectedDocumentsMessage(message),
          )
        : [];
      const insertIndex = lastHumanIndex >= 0 ? lastHumanIndex + 1 : 0;
      const messagesWithProgress = preservedSynthetic.length
        ? [
            ...baseMessages.slice(0, insertIndex),
            ...preservedSynthetic,
            ...baseMessages.slice(insertIndex),
          ]
        : baseMessages;
      return messagesWithProgress;
    });
  }, [streamValue.messages, streamValue.isLoading, setMessages]);

  const submitWithToolState = useCallback(
    (
      values: Parameters<typeof streamValue.submit>[0],
      options?: Parameters<typeof streamValue.submit>[1],
    ) => {
      const hasMessages =
        values &&
        typeof values === "object" &&
        "messages" in values &&
        Array.isArray((values as any).messages);
      const hasResumeCommand =
        options &&
        typeof options === "object" &&
        "command" in options &&
        (options as any).command &&
        typeof (options as any).command === "object" &&
        "resume" in (options as any).command;

      if (hasMessages || hasResumeCommand) {
        streamStateRef.current = {
          pipelineSteps: [],
        };
      }

      const requestedStreamMode = Array.isArray((options as any)?.streamMode)
        ? ((options as any).streamMode as string[])
        : [];
      const streamMode = Array.from(
        new Set(["messages", "updates", "custom", ...requestedStreamMode]),
      );
      streamValue.submit(values as any, {
        ...(options as Record<string, any> | undefined),
        streamMode,
      } as any);
    },
    [streamValue],
  );

  const contextValue = useMemo<StreamContextType>(
    () =>
      ({
        get values() {
          return streamValue.values;
        },
        get error() {
          return streamValue.error;
        },
        get isLoading() {
          return streamValue.isLoading;
        },
        stop: streamValue.stop,
        submit: submitWithToolState,
        get runId() {
          return streamStateRef.current?.runId;
        },
        get branch() {
          return streamValue.branch;
        },
        setBranch: streamValue.setBranch,
        get history() {
          return streamValue.history;
        },
        get experimental_branchTree() {
          return streamValue.experimental_branchTree;
        },
        get interrupt() {
          return streamValue.interrupt;
        },
        get messages() {
          return messages;
        },
        getMessagesMetadata: streamValue.getMessagesMetadata,
        client: streamValue.client,
        assistantId: streamValue.assistantId,
      }) as StreamContextType,
    [messages, streamValue, submitWithToolState],
  );

  useEffect(() => {
    checkGraphStatus(apiUrl, apiKey).then((ok) => {
      if (!ok) {
        toast.error("Failed to connect to LangGraph server", {
          description: () => (
            <p>
              Please ensure your graph is running at <code>{apiUrl}</code> and
              your API key is correctly set (if connecting to a deployed graph).
            </p>
          ),
          duration: 10000,
          richColors: true,
          closeButton: true,
        });
      }
    });
  }, [apiKey, apiUrl]);

  // Don't render children until auth is fully loaded
  if (authLoading) {
    return (
      <div className="flex min-h-screen w-full items-center justify-center">
        <div className="text-center">
          <div className="border-primary mx-auto mb-4 h-8 w-8 animate-spin rounded-full border-b-2"></div>
          <p className="text-muted-foreground">Loading...</p>
        </div>
      </div>
    );
  }

  return (
    <StreamContext.Provider value={contextValue}>
      {children}
    </StreamContext.Provider>
  );
};

// Default values for the form
type SetupStep = "provider" | "models" | "settings";
type ApiKeyValidationStatus = "idle" | "validating" | "valid" | "invalid";
type ModelValidationStatus = "idle" | "validating" | "valid" | "invalid";

type ProviderRow = {
  id: string;
  name: string;
};

type ModelRow = {
  id: string;
  provider_id?: string | null;
  name?: string | null;
  model?: string | null;
  model_type?: string | null;
};

type ConfigurationStatus = {
  configured?: boolean;
  missing?: string[];
};

export const StreamProvider: React.FC<{ children: ReactNode }> = ({
  children,
}) => {
  const { user, isLoading: authLoading } = useAuthContext();
  // Get environment variables
  const envApiUrl: string = getApiUrl();
  const envAssistantId: string | undefined =
    process.env.NEXT_PUBLIC_ASSISTANT_ID;
  const envApiKey: string | undefined =
    process.env.NEXT_PUBLIC_LANGSMITH_API_KEY;

  // Use URL params with env var fallbacks
  const [apiUrl] = useQueryState("apiUrl", {
    defaultValue: envApiUrl || "",
  });
  const [assistantId] = useQueryState("assistantId", {
    defaultValue: envAssistantId || "",
  });

  // For API key, use localStorage with env var fallback
  const [apiKey] = useState(() => {
    const storedKey = getApiKey();
    return storedKey || envApiKey || "";
  });

  const userRole =
    user?.role ??
    user?.roles?.[0]?.name ??
    (typeof user?.metadata?.role === "string" ? user.metadata.role : undefined);
  const isAdmin = userRole === "admin";
  const [configurationLoading, setConfigurationLoading] = useState(false);
  const [missingSetupSteps, setMissingSetupSteps] = useState<SetupStep[]>([]);
  const [activeSetupStep, setActiveSetupStep] = useState<SetupStep | null>(null);
  const [providers, setProviders] = useState<ProviderRow[]>([]);
  const [models, setModels] = useState<ModelRow[]>([]);
  const [providerOptions, setProviderOptions] = useState<string[]>([]);
  const [setupSubmitting, setSetupSubmitting] = useState(false);
  const [providerFormValues, setProviderFormValues] = useState({
    name: "",
    type: "cloud",
    base_url: "",
    api_key: "",
  });
  const [modelFormValues, setModelFormValues] = useState({
    provider_id: "",
    name: "",
    model: "",
    model_type: "chat",
    context_size: "8192",
    input_cost: "0",
    output_cost: "0",
    embedding_dimension: "",
  });
  const [settingsFormValues, setSettingsFormValues] = useState({
    temperature: "0.2",
    max_tokens: "1024",
    chunk_size: "500",
    chunk_overlap: "100",
    chat_provider_id: "",
    chat_model_id: "",
    embedding_provider_id: "",
    embedding_model_id: "",
  });
  const [apiKeyValidation, setApiKeyValidation] = useState<{
    status: ApiKeyValidationStatus;
    message: string;
  }>({ status: "idle", message: "" });
  const [modelValidation, setModelValidation] = useState<{
    status: ModelValidationStatus;
    message: string;
  }>({ status: "idle", message: "" });
  const apiKeyValidationId = useRef(0);
  const modelValidationId = useRef(0);

  const loadProvidersAndModels = useCallback(async () => {
    const [providersPayload, modelsPayload] = await Promise.all([
      llmProvidersApi.list({ limit: 200 }),
      llmModelsApi.list({ limit: 200 }),
    ]);
    const providerItems = Array.isArray(providersPayload.data) ? providersPayload.data : [];
    const modelItems = Array.isArray(modelsPayload.data) ? modelsPayload.data : [];
    setProviders(providerItems as ProviderRow[]);
    setModels(modelItems as ModelRow[]);
    if (providerItems.length > 0) {
      const firstProviderId = String((providerItems[0] as ProviderRow).id ?? "");
      setModelFormValues((prev) => ({
        ...prev,
        provider_id: prev.provider_id || firstProviderId,
      }));
    }
  }, []);

  const refreshConfigurationStatus = useCallback(async () => {
    setConfigurationLoading(true);
    try {
      const status = (await llmConfigurationApi.status()) as ConfigurationStatus;
      const rawMissing = Array.isArray(status?.missing) ? status.missing : [];
      const missing = rawMissing.filter(
        (item): item is SetupStep =>
          item === "provider" || item === "models" || item === "settings",
      );
      setMissingSetupSteps(missing);
      if (missing.length > 0 && isAdmin) {
        const requests: Promise<unknown>[] = [loadProvidersAndModels()];
        if (missing.includes("provider")) {
          requests.push(llmProvidersApi.options().then((items) => {
            setProviderOptions(Array.isArray(items) ? (items as string[]) : []);
          }));
        }
        await Promise.all(requests);
      }
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Failed to load application configuration status.",
      );
      setMissingSetupSteps([]);
    } finally {
      setConfigurationLoading(false);
    }
  }, [isAdmin, loadProvidersAndModels]);

  useEffect(() => {
    if (authLoading) return;
    refreshConfigurationStatus();
  }, [authLoading, refreshConfigurationStatus]);

  const currentSetupStep = missingSetupSteps[0];
  const setupStep = activeSetupStep ?? currentSetupStep;
  const missingModelTypes = useMemo(() => {
    const types = new Set(
      models
        .map((item) => String(item.model_type ?? "").trim().toLowerCase())
        .filter(Boolean),
    );
    return ["chat", "embedding"].filter((item) => !types.has(item));
  }, [models]);
  const chatModels = useMemo(
    () =>
      models.filter(
        (item) => String(item.model_type ?? "").trim().toLowerCase() === "chat",
      ),
    [models],
  );
  const embeddingModels = useMemo(
    () =>
      models.filter(
        (item) => String(item.model_type ?? "").trim().toLowerCase() === "embedding",
      ),
    [models],
  );
  const chatProviderIds = useMemo(
    () => new Set(chatModels.map((model) => String(model.provider_id ?? ""))),
    [chatModels],
  );
  const chatProviders = useMemo(
    () =>
      providers.filter((provider) => chatProviderIds.has(String(provider.id ?? ""))),
    [providers, chatProviderIds],
  );
  const chatModelsByProvider = useMemo(
    () =>
      chatModels.filter(
        (model) =>
          String(model.provider_id ?? "") === settingsFormValues.chat_provider_id,
      ),
    [chatModels, settingsFormValues.chat_provider_id],
  );
  const embeddingModelsByProvider = useMemo(
    () =>
      embeddingModels.filter(
        (model) =>
          String(model.provider_id ?? "") ===
          settingsFormValues.embedding_provider_id,
      ),
    [embeddingModels, settingsFormValues.embedding_provider_id],
  );

  useEffect(() => {
    if (!currentSetupStep) {
      setActiveSetupStep(null);
      return;
    }
    if (!activeSetupStep) {
      setActiveSetupStep(currentSetupStep);
    }
  }, [activeSetupStep, currentSetupStep]);

  useEffect(() => {
    if (setupStep !== "models") return;
    if (missingModelTypes.length === 0) return;
    setModelFormValues((prev) => ({
      ...prev,
      model_type: prev.model_type || missingModelTypes[0],
    }));
  }, [setupStep, missingModelTypes]);

  useEffect(() => {
    if (setupStep !== "settings") return;
    setSettingsFormValues((prev) => {
      const next = { ...prev };
      if (!next.chat_provider_id) {
        next.chat_provider_id = chatProviders[0]?.id ?? "";
      }
      if (!next.chat_model_id) {
        next.chat_model_id =
          chatModels.find((model) => model.provider_id === next.chat_provider_id)
            ?.id ?? "";
      }
      if (!next.embedding_provider_id) {
        next.embedding_provider_id = providers[0]?.id ?? "";
      }
      if (!next.embedding_model_id) {
        next.embedding_model_id =
          embeddingModels.find(
            (model) => model.provider_id === next.embedding_provider_id,
          )?.id ?? "";
      }
      return next;
    });
  }, [chatModels, chatProviders, setupStep, embeddingModels, providers]);

  useEffect(() => {
    const trimmedName = providerFormValues.name.trim();
    const trimmedApiKey = providerFormValues.api_key.trim();
    if (!trimmedName || trimmedName.toLowerCase() === "ollama") {
      setApiKeyValidation({ status: "idle", message: "" });
      return;
    }
    if (!trimmedApiKey) {
      setApiKeyValidation({ status: "idle", message: "" });
      return;
    }
    const currentId = ++apiKeyValidationId.current;
    const timer = window.setTimeout(async () => {
      setApiKeyValidation({
        status: "validating",
        message: "Validating API key...",
      });
      try {
        const result = (await llmProvidersApi.validate({
          name: trimmedName,
          api_key: trimmedApiKey,
          base_url: null,
        })) as { valid?: boolean; message?: string };
        if (apiKeyValidationId.current !== currentId) return;
        const isValid = Boolean(result?.valid);
        setApiKeyValidation({
          status: isValid ? "valid" : "invalid",
          message:
            result?.message ||
            (isValid ? "API key is valid." : "API key is invalid."),
        });
      } catch (error) {
        if (apiKeyValidationId.current !== currentId) return;
        setApiKeyValidation({
          status: "invalid",
          message:
            error instanceof Error
              ? error.message
              : "API key validation failed.",
        });
      }
    }, 700);
    return () => window.clearTimeout(timer);
  }, [providerFormValues.api_key, providerFormValues.name]);

  useEffect(() => {
    const providerId = modelFormValues.provider_id.trim();
    const modelName = modelFormValues.model.trim();
    const modelType = modelFormValues.model_type;
    if (!providerId || !modelName || !modelType) {
      setModelValidation({ status: "idle", message: "" });
      return;
    }
    const currentId = ++modelValidationId.current;
    const timer = window.setTimeout(async () => {
      setModelValidation({
        status: "validating",
        message: "Validating model...",
      });
      try {
        const result = (await llmModelsApi.validate({
          provider_id: providerId,
          model: modelName,
          model_type: modelType,
        })) as { valid?: boolean; message?: string };
        if (modelValidationId.current !== currentId) return;
        const isValid = Boolean(result?.valid);
        setModelValidation({
          status: isValid ? "valid" : "invalid",
          message:
            result?.message ||
            (isValid ? "Model is valid." : "Model validation failed."),
        });
      } catch (error) {
        if (modelValidationId.current !== currentId) return;
        setModelValidation({
          status: "invalid",
          message:
            error instanceof Error
              ? error.message
              : "Model validation failed.",
        });
      }
    }, 700);
    return () => window.clearTimeout(timer);
  }, [modelFormValues.model, modelFormValues.model_type, modelFormValues.provider_id]);

  const handleCreateProvider = useCallback(async () => {
    const name = providerFormValues.name.trim();
    const providerType = providerFormValues.type.trim();
    const apiKeyValue = providerFormValues.api_key.trim();
    if (!name || !providerType) {
      toast.error("Provider and type are required.");
      return;
    }
    if (name.toLowerCase() !== "ollama" && !apiKeyValue) {
      toast.error("API key is required for this provider.");
      return;
    }
    if (name.toLowerCase() !== "ollama") {
      if (apiKeyValidation.status === "validating") {
        toast.error("API key validation is in progress.");
        return;
      }
      if (apiKeyValidation.status !== "valid") {
        toast.error("API key must be validated.");
        return;
      }
    }
    setSetupSubmitting(true);
    try {
      await llmProvidersApi.create({
        name,
        type: providerType,
        base_url: null,
        api_key: apiKeyValue || null,
        is_active: true,
      });
      toast.success("Provider created.");
      setProviderFormValues({
        name: "",
        type: "cloud",
        base_url: "",
        api_key: "",
      });
      setApiKeyValidation({ status: "idle", message: "" });
      setActiveSetupStep("models");
      await refreshConfigurationStatus();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to create provider.");
    } finally {
      setSetupSubmitting(false);
    }
  }, [apiKeyValidation.status, providerFormValues, refreshConfigurationStatus]);

  const handleCreateModel = useCallback(async () => {
    const providerId = modelFormValues.provider_id.trim();
    const modelType = modelFormValues.model_type.trim().toLowerCase();
    const contextSize = Number(modelFormValues.context_size);
    const inputCost = Number(modelFormValues.input_cost);
    const outputCost = Number(modelFormValues.output_cost);
    const embeddingDimension =
      modelFormValues.embedding_dimension.trim() === ""
        ? null
        : Number(modelFormValues.embedding_dimension);
    if (!providerId || !modelFormValues.name.trim() || !modelFormValues.model.trim()) {
      toast.error("Provider, name, and model are required.");
      return;
    }
    if (
      Number.isNaN(contextSize) ||
      Number.isNaN(inputCost) ||
      Number.isNaN(outputCost) ||
      (embeddingDimension !== null && Number.isNaN(embeddingDimension))
    ) {
      toast.error("Please enter valid numeric values.");
      return;
    }
    if (modelType !== "chat" && modelType !== "embedding") {
      toast.error("Model type must be chat or embedding.");
      return;
    }
    if (modelValidation.status === "validating") {
      toast.error("Model validation is in progress.");
      return;
    }
    if (modelValidation.status !== "valid") {
      toast.error("Model must be validated.");
      return;
    }
    setSetupSubmitting(true);
    try {
      await llmModelsApi.create({
        provider_id: providerId,
        name: modelFormValues.name.trim(),
        model: modelFormValues.model.trim(),
        model_type: modelType,
        context_size: contextSize,
        input_cost: inputCost,
        output_cost: outputCost,
        embedding_dimension: modelType === "embedding" ? embeddingDimension : null,
        is_active: true,
      });
      toast.success("Model created.");
      setModelFormValues((prev) => ({
        ...prev,
        name: "",
        model: "",
        embedding_dimension: "",
      }));
      setModelValidation({ status: "idle", message: "" });
      setActiveSetupStep("settings");
      await refreshConfigurationStatus();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to create model.");
    } finally {
      setSetupSubmitting(false);
    }
  }, [modelFormValues, modelValidation.status, refreshConfigurationStatus]);

  const handleCreateSettings = useCallback(async () => {
    const temperature = Number(settingsFormValues.temperature);
    const maxTokens = Number(settingsFormValues.max_tokens);
    const chunkSize = Number(settingsFormValues.chunk_size);
    const chunkOverlap = Number(settingsFormValues.chunk_overlap);
    if (
      Number.isNaN(temperature) ||
      Number.isNaN(maxTokens) ||
      Number.isNaN(chunkSize) ||
      Number.isNaN(chunkOverlap)
    ) {
      toast.error("Please enter valid numeric values.");
      return;
    }
    const modelConfig: Record<string, unknown> = {};
    if (settingsFormValues.chat_provider_id) {
      modelConfig.chat_provider_id = settingsFormValues.chat_provider_id;
    }
    if (settingsFormValues.chat_model_id) {
      modelConfig.chat_model_id = settingsFormValues.chat_model_id;
    }
    if (settingsFormValues.embedding_provider_id) {
      modelConfig.embedding_provider_id = settingsFormValues.embedding_provider_id;
    }
    if (settingsFormValues.embedding_model_id) {
      modelConfig.embedding_model_id = settingsFormValues.embedding_model_id;
    }
    setSetupSubmitting(true);
    try {
      await llmSettingsApi.create({
        temperature,
        max_tokens: maxTokens,
        chunk_size: chunkSize,
        chunk_overlap: chunkOverlap,
        model_config: Object.keys(modelConfig).length ? modelConfig : null,
      });
      toast.success("Settings created.");
      await refreshConfigurationStatus();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to create settings.");
    } finally {
      setSetupSubmitting(false);
    }
  }, [refreshConfigurationStatus, settingsFormValues]);


  const showAdminSetupModal = isAdmin && missingSetupSteps.length > 0;
  const showUserNotConfiguredModal = !isAdmin && missingSetupSteps.length > 0;

  return (
    <>
      <StreamSession apiKey={apiKey} apiUrl={apiUrl} assistantId={assistantId}>
        {children}
      </StreamSession>
      {showAdminSetupModal ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-2xl rounded-lg border bg-background shadow-lg">
            <div className="border-b p-6">
              <h2 className="text-xl font-semibold">
                Application setup required
              </h2>
              <p className="text-sm text-muted-foreground">
                Complete the required configuration before users can use the application.
              </p>
            </div>
            <div className="space-y-4 p-6">
              {configurationLoading ? (
                <p className="text-sm text-muted-foreground">Loading setup status...</p>
              ) : null}
              {setupStep === "provider" ? (
                <>
                  <div className="space-y-2">
                    <Label>Provider</Label>
                    <select
                      className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                      value={providerFormValues.name}
                      onChange={(event) =>
                        setProviderFormValues((prev) => ({
                          ...prev,
                          name: event.target.value,
                        }))
                      }
                    >
                      <option value="">Select provider</option>
                      {providerOptions.map((option) => (
                        <option key={option} value={option}>
                          {option}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="space-y-2">
                    <Label>Type</Label>
                    <select
                      className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                      value={providerFormValues.type}
                      onChange={(event) =>
                        setProviderFormValues((prev) => ({
                          ...prev,
                          type: event.target.value,
                        }))
                      }
                    >
                      <option value="cloud">Cloud</option>
                      <option value="local">Local</option>
                    </select>
                  </div>
                  <div className="space-y-2">
                    <Label>API Key</Label>
                    <PasswordInput
                      value={providerFormValues.api_key}
                      onChange={(event) =>
                        setProviderFormValues((prev) => ({
                          ...prev,
                          api_key: event.target.value,
                        }))
                      }
                    />
                    {apiKeyValidation.status !== "idle" ? (
                      <p
                        className={
                          apiKeyValidation.status === "valid"
                            ? "text-xs text-emerald-600"
                            : apiKeyValidation.status === "invalid"
                              ? "text-xs text-red-600"
                              : "text-xs text-muted-foreground"
                        }
                      >
                        {apiKeyValidation.message}
                      </p>
                    ) : null}
                  </div>
                  <div className="flex justify-end">
                    <Button onClick={handleCreateProvider} disabled={setupSubmitting}>
                      {setupSubmitting ? "Saving..." : "Add Provider"}
                    </Button>
                  </div>
                </>
              ) : null}
              {setupStep === "models" ? (
                <>
                  <div className="rounded-md border px-3 py-2 text-xs text-muted-foreground">
                    Missing model types: {missingModelTypes.join(", ") || "none"}
                  </div>
                  <div className="space-y-2">
                    <Label>Provider</Label>
                    <select
                      className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                      value={modelFormValues.provider_id}
                      onChange={(event) =>
                        setModelFormValues((prev) => ({
                          ...prev,
                          provider_id: event.target.value,
                        }))
                      }
                    >
                      <option value="">Select provider</option>
                      {providers.map((provider) => (
                        <option key={provider.id} value={provider.id}>
                          {provider.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="space-y-2">
                    <Label>Model Type</Label>
                    <select
                      className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                      value={modelFormValues.model_type}
                      onChange={(event) =>
                        setModelFormValues((prev) => ({
                          ...prev,
                          model_type: event.target.value,
                        }))
                      }
                    >
                      <option value="chat">chat</option>
                      <option value="embedding">embedding</option>
                    </select>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-2">
                      <Label>Name</Label>
                      <Input
                        value={modelFormValues.name}
                        onChange={(event) =>
                          setModelFormValues((prev) => ({
                            ...prev,
                            name: event.target.value,
                          }))
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label>Model</Label>
                      <Input
                        value={modelFormValues.model}
                        onChange={(event) =>
                          setModelFormValues((prev) => ({
                            ...prev,
                            model: event.target.value,
                          }))
                        }
                      />
                    </div>
                    {modelValidation.status !== "idle" ? (
                      <div className="space-y-2 sm:col-span-2">
                        <p
                          className={
                            modelValidation.status === "valid"
                              ? "text-xs text-emerald-600"
                              : modelValidation.status === "invalid"
                                ? "text-xs text-red-600"
                                : "text-xs text-muted-foreground"
                          }
                        >
                          {modelValidation.message}
                        </p>
                      </div>
                    ) : null}
                    <div className="space-y-2">
                      <Label>Context Size</Label>
                      <Input
                        value={modelFormValues.context_size}
                        onChange={(event) =>
                          setModelFormValues((prev) => ({
                            ...prev,
                            context_size: event.target.value,
                          }))
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label>Input Cost</Label>
                      <Input
                        value={modelFormValues.input_cost}
                        onChange={(event) =>
                          setModelFormValues((prev) => ({
                            ...prev,
                            input_cost: event.target.value,
                          }))
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label>Output Cost</Label>
                      <Input
                        value={modelFormValues.output_cost}
                        onChange={(event) =>
                          setModelFormValues((prev) => ({
                            ...prev,
                            output_cost: event.target.value,
                          }))
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label>Embedding Dimension</Label>
                      <Input
                        value={modelFormValues.embedding_dimension}
                        onChange={(event) =>
                          setModelFormValues((prev) => ({
                            ...prev,
                            embedding_dimension: event.target.value,
                          }))
                        }
                      />
                    </div>
                  </div>
                  <div className="flex justify-between">
                    <Button
                      variant="outline"
                      onClick={() => setActiveSetupStep("provider")}
                      disabled={setupSubmitting}
                    >
                      Back
                    </Button>
                    <Button onClick={handleCreateModel} disabled={setupSubmitting}>
                      {setupSubmitting ? "Saving..." : "Add Model"}
                    </Button>
                  </div>
                </>
              ) : null}
              {setupStep === "settings" ? (
                <>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-2">
                      <Label>Chat provider</Label>
                      <select
                        className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                        value={settingsFormValues.chat_provider_id}
                        onChange={(event) =>
                          setSettingsFormValues((prev) => ({
                            ...prev,
                            chat_provider_id: event.target.value,
                            chat_model_id:
                              chatModels.find(
                                (model) =>
                                  String(model.provider_id ?? "") ===
                                  event.target.value,
                              )?.id ?? "",
                          }))
                        }
                      >
                        <option value="">Select provider</option>
                        {chatProviders.map((provider) => (
                          <option key={provider.id} value={provider.id}>
                            {provider.name}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="space-y-2">
                      <Label>Chat model</Label>
                      <select
                        className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                        value={settingsFormValues.chat_model_id}
                        onChange={(event) =>
                          setSettingsFormValues((prev) => ({
                            ...prev,
                            chat_model_id: event.target.value,
                          }))
                        }
                      >
                        <option value="">Select model</option>
                        {chatModelsByProvider.map((model) => (
                          <option key={model.id} value={model.id}>
                            {model.name} ({model.model})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="space-y-2">
                      <Label>Embedding provider</Label>
                      <select
                        className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                        value={settingsFormValues.embedding_provider_id}
                        onChange={(event) =>
                          setSettingsFormValues((prev) => ({
                            ...prev,
                            embedding_provider_id: event.target.value,
                            embedding_model_id:
                              embeddingModels.find(
                                (model) =>
                                  String(model.provider_id ?? "") ===
                                  event.target.value,
                              )?.id ?? "",
                          }))
                        }
                      >
                        <option value="">Select provider</option>
                        {providers.map((provider) => (
                          <option key={provider.id} value={provider.id}>
                            {provider.name}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="space-y-2">
                      <Label>Embedding model</Label>
                      <select
                        className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                        value={settingsFormValues.embedding_model_id}
                        onChange={(event) =>
                          setSettingsFormValues((prev) => ({
                            ...prev,
                            embedding_model_id: event.target.value,
                          }))
                        }
                      >
                        <option value="">Select model</option>
                        {embeddingModelsByProvider.map((model) => (
                          <option key={model.id} value={model.id}>
                            {model.name} ({model.model})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="space-y-2">
                      <Label>Temperature</Label>
                      <Input
                        value={settingsFormValues.temperature}
                        onChange={(event) =>
                          setSettingsFormValues((prev) => ({
                            ...prev,
                            temperature: event.target.value,
                          }))
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label>Max Tokens</Label>
                      <Input
                        value={settingsFormValues.max_tokens}
                        onChange={(event) =>
                          setSettingsFormValues((prev) => ({
                            ...prev,
                            max_tokens: event.target.value,
                          }))
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label>Chunk Size</Label>
                      <Input
                        value={settingsFormValues.chunk_size}
                        onChange={(event) =>
                          setSettingsFormValues((prev) => ({
                            ...prev,
                            chunk_size: event.target.value,
                          }))
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label>Chunk Overlap</Label>
                      <Input
                        value={settingsFormValues.chunk_overlap}
                        onChange={(event) =>
                          setSettingsFormValues((prev) => ({
                            ...prev,
                            chunk_overlap: event.target.value,
                          }))
                        }
                      />
                    </div>
                  </div>
                  <div className="flex justify-between">
                    <Button
                      variant="outline"
                      onClick={() => setActiveSetupStep("models")}
                      disabled={setupSubmitting}
                    >
                      Back
                    </Button>
                    <Button onClick={handleCreateSettings} disabled={setupSubmitting}>
                      {setupSubmitting ? "Saving..." : "Add Settings"}
                    </Button>
                  </div>
                </>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
      {showUserNotConfiguredModal ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-lg rounded-lg border bg-background p-6 shadow-lg">
            <h2 className="text-xl font-semibold">Application is not configured</h2>
            <p className="mt-2 text-sm text-muted-foreground">
              Your application is not configured yet. Please contact your administrator.
            </p>
          </div>
        </div>
      ) : null}
    </>
  );
};

// Create a custom hook to use the context
export const useStreamContext = (): StreamContextType => {
  const context = useContext(StreamContext);
  if (context === undefined) {
    throw new Error("useStreamContext must be used within a StreamProvider");
  }
  return context;
};

export default StreamContext;
