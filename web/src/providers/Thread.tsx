import { Thread } from "@langchain/langgraph-sdk";
import { useQueryState } from "nuqs";
import {
  createContext,
  useContext,
  ReactNode,
  useCallback,
  useState,
  useEffect,
  useRef,
  Dispatch,
  SetStateAction,
} from "react";
import { createClient } from "./client";
import { useAuthContext } from "@/providers/Auth";
import { ModelOptions } from "@/app/types";
import { authenticatedFetch } from "@/lib/auth/authService";
import { getApiUrl } from "@/lib/utils";

// ─── Context type ─────────────────────────────────────────────────────────────

interface ThreadContextType {
  getThreads: () => Promise<Thread[]>;
  threads: Thread[];
  setThreads: Dispatch<SetStateAction<Thread[]>>;
  threadsLoading: boolean;
  setThreadsLoading: Dispatch<SetStateAction<boolean>>;
  selectedModel: ModelOptions;
  setSelectedModel: Dispatch<SetStateAction<ModelOptions>>;
  deleteThread: (threadId: string) => Promise<boolean>;
  updateThreadMetadata: (
    threadId: string,
    userId: string,
    metadata?: Record<string, any>,
  ) => Promise<boolean>;
  cancelRun: (threadId: string, runId: string) => Promise<boolean>;
}

const ThreadContext = createContext<ThreadContextType | undefined>(undefined);

// ─── Constants ────────────────────────────────────────────────────────────────

const DEFAULT_THREAD_LIMIT = 100;

// ─── Helpers ──────────────────────────────────────────────────────────────────

function buildCancelRunUrl(
  baseUrl: string,
  threadId: string,
  runId: string,
): string {
  const trimmed = baseUrl.replace(/\/+$/, "");
  return `${trimmed}/threads/${threadId}/runs/${runId}/cancel`;
}

// ─── Provider ─────────────────────────────────────────────────────────────────

export function ThreadProvider({ children }: { children: ReactNode }) {
  const envApiUrl: string = getApiUrl();

  const [apiUrl] = useQueryState("apiUrl", {
    defaultValue: envApiUrl || "",
  });

  const finalApiUrl = apiUrl || envApiUrl;

  const [selectedModel, setSelectedModel] = useState<ModelOptions>(
    "groq/llama-3.3-70b-versatile",
  );
  const [threads, setThreads] = useState<Thread[]>([]);
  const [threadsLoading, setThreadsLoading] = useState(false);
  const {
    session,
    isLoading: authLoading,
    isAuthenticated,
  } = useAuthContext();

  const lastFetchKeyRef = useRef<string | null>(null);
  const isFetchingRef = useRef(false);
  // Track mount state to prevent state updates after unmount
  const isMountedRef = useRef(true);
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  // ── getThreads ────────────────────────────────────────────────────────────

  const getThreads = useCallback(async (): Promise<Thread[]> => {
    if (!finalApiUrl || !session?.user?.id) {
      return [];
    }
    const jwt = session?.accessToken || undefined;
    const client = createClient(finalApiUrl, jwt, authenticatedFetch);

    const threads = await client.threads.search({
      metadata: {
        user_id: session?.user?.id || "",
      },
      limit: DEFAULT_THREAD_LIMIT,
    });
    return threads;
  }, [finalApiUrl, session]);

  // ── updateThreadMetadata ──────────────────────────────────────────────────

  const updateThreadMetadata = useCallback(
    async (
      threadId: string,
      userId: string,
      metadata?: Record<string, any>,
    ): Promise<boolean> => {
      if (!finalApiUrl || !threadId || !userId) {
        return false;
      }
      try {
        const jwt = session?.accessToken || undefined;
        const client = createClient(finalApiUrl, jwt, authenticatedFetch);
        const newMetadata = {
          user_id: userId,
          ...metadata,
          updated_at: new Date().toISOString(),
        };
        await client.threads.update(threadId, {
          metadata: newMetadata,
        });

        // Optimistically update local state
        setThreads((prev) =>
          prev.map((t) =>
            t.thread_id === threadId
              ? { ...t, metadata: { ...t.metadata, ...newMetadata } }
              : t,
          ),
        );

        return true;
      } catch {
        return false;
      }
    },
    [finalApiUrl, session?.accessToken],
  );

  // ── deleteThread (optimistic remove with rollback on failure) ─────────────

  const deleteThread = useCallback(
    async (threadId: string): Promise<boolean> => {
      if (!finalApiUrl || !threadId) return false;
      const jwt = session?.accessToken || undefined;

      // Snapshot for rollback
      let snapshot: Thread[] = [];
      setThreads((prev) => {
        snapshot = prev;
        return prev.filter((thread) => thread.thread_id !== threadId);
      });

      try {
        const client = createClient(finalApiUrl, jwt, authenticatedFetch);
        await client.threads.delete(threadId);
        return true;
      } catch {
        // Rollback on failure
        if (isMountedRef.current) {
          setThreads(snapshot);
        }
        return false;
      }
    },
    [finalApiUrl, session?.accessToken],
  );

  // ── cancelRun ─────────────────────────────────────────────────────────────

  const cancelRun = useCallback(
    async (threadId: string, runId: string): Promise<boolean> => {
      if (!finalApiUrl || !threadId || !runId) return false;
      try {
        const res = await authenticatedFetch(
          buildCancelRunUrl(finalApiUrl, threadId, runId),
          { method: "POST" },
        );
        return res.ok;
      } catch {
        return false;
      }
    },
    [finalApiUrl],
  );

  // ── Initial thread fetch ──────────────────────────────────────────────────

  useEffect(() => {
    if (authLoading) return;
    if (!isAuthenticated) return;
    if (isFetchingRef.current) return;

    const fetchKey = `${finalApiUrl ?? ""}|${session?.user?.id ?? ""}`;
    if (lastFetchKeyRef.current === fetchKey && threads.length > 0) {
      return;
    }
    lastFetchKeyRef.current = fetchKey;
    isFetchingRef.current = true;
    setThreadsLoading(true);

    getThreads()
      .then((result) => {
        if (isMountedRef.current) {
          setThreads(result);
        }
      })
      .catch(() => {
        // Silently fail — threads will remain empty
      })
      .finally(() => {
        if (isMountedRef.current) {
          setThreadsLoading(false);
        }
        isFetchingRef.current = false;
      });
  }, [
    authLoading,
    isAuthenticated,
    finalApiUrl,
    session?.user?.id,
    getThreads,
    threads.length,
  ]);

  // ── Context value ─────────────────────────────────────────────────────────

  const value: ThreadContextType = {
    getThreads,
    threads,
    setThreads,
    threadsLoading,
    setThreadsLoading,
    selectedModel,
    setSelectedModel,
    updateThreadMetadata,
    deleteThread,
    cancelRun,
  };

  return (
    <ThreadContext.Provider value={value}>{children}</ThreadContext.Provider>
  );
}

// ─── Hook ─────────────────────────────────────────────────────────────────────

export function useThreads(): ThreadContextType {
  const context = useContext(ThreadContext);
  if (context === undefined) {
    throw new Error("useThreads must be used within a ThreadProvider");
  }
  return context;
}
