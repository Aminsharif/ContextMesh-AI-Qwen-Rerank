"use client";

import React, {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  useCallback,
} from "react";
import { ApiAuthProvider } from "@/lib/auth/auth-utils";
import {
  AuthProvider as CustomAuthProvider,
  Session,
  User,
  AuthCredentials,
  AuthError,
} from "@/lib/auth/types";
import { getClientSessionSnapshot } from "@/lib/auth/authService";

// ─── Constants ────────────────────────────────────────────────────────────────

const AUTH_STORAGE_KEY = "auth-session";
/** Refresh the token this many ms before it actually expires. */
const REFRESH_BUFFER_MS = 60_000;
/** Maximum retry attempts for session refresh. */
const MAX_REFRESH_RETRIES = 3;

// ─── Context type ─────────────────────────────────────────────────────────────

interface AuthContextProps {
  session: Session | null;
  user: User | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  refreshSession: () => Promise<Session | null>;
  signIn: (credentials: AuthCredentials) => Promise<{
    user: User | null;
    session: Session | null;
    error: AuthError | null;
  }>;
  signUp: (credentials: AuthCredentials) => Promise<{
    user: User | null;
    session: Session | null;
    error: AuthError | null;
  }>;
  signInWithGoogle: () => Promise<{
    user: User | null;
    session: Session | null;
    error: AuthError | null;
  }>;
  signOut: () => Promise<{ error: AuthError | null }>;
  resetPassword: (email: string) => Promise<{ error: AuthError | null }>;
  updatePassword: (payload: {
    currentPassword: string;
    newPassword: string;
  }) => Promise<{ error: AuthError | null }>;
  updateUser: (attributes: Partial<User>) => Promise<{
    user: User | null;
    error: AuthError | null;
  }>;
}

// ─── Default provider singleton ───────────────────────────────────────────────

const authProvider = new ApiAuthProvider({
  redirectUrl:
    typeof window !== "undefined" ? window.location.origin : undefined,
});

// ─── Context ──────────────────────────────────────────────────────────────────

const AuthContext = createContext<AuthContextProps | undefined>(undefined);

// ─── Secure storage helpers ───────────────────────────────────────────────────

const storeSessionInStorage = (session: Session | null): void => {
  if (typeof window === "undefined") return;
  try {
    if (session) {
      localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(session));
    } else {
      localStorage.removeItem(AUTH_STORAGE_KEY);
    }
  } catch {
    // localStorage unavailable (quota exceeded, private browsing)
  }
};

const getSessionFromStorage = (): Session | null => {
  if (typeof window === "undefined") return null;
  try {
    const stored = localStorage.getItem(AUTH_STORAGE_KEY);
    return stored ? (JSON.parse(stored) as Session) : null;
  } catch {
    return null;
  }
};

// ─── Provider ─────────────────────────────────────────────────────────────────

export function AuthProvider({
  children,
  customAuthProvider,
  initialSession = null,
}: {
  children: React.ReactNode;
  customAuthProvider?: CustomAuthProvider;
  initialSession?: Session | null;
}) {
  const provider = customAuthProvider || authProvider;

  const initialSnapshot = getClientSessionSnapshot() || initialSession;

  const [session, setSession] = useState<Session | null>(initialSnapshot);
  const [user, setUser] = useState<User | null>(initialSnapshot?.user ?? null);
  const [isLoading, setIsLoading] = useState(true);

  // Ref to track latest session without causing useCallback dependency cycles
  const sessionRef = useRef<Session | null>(initialSnapshot);
  // Ref-based lock to prevent concurrent refresh calls
  const isRefreshingRef = useRef(false);
  // Stable provider ref so effects don't re-run on provider identity change
  const providerRef = useRef(provider);
  providerRef.current = provider;
  // Track mount state to prevent state updates after unmount
  const isMountedRef = useRef(true);
  useEffect(() => {
    isMountedRef.current = true;
    return () => { isMountedRef.current = false; };
  }, []);

  // ── Apply session helper ──────────────────────────────────────────────────

  const applySession = useCallback((s: Session | null) => {
    if (!isMountedRef.current) return;
    sessionRef.current = s;
    setSession(s);
    setUser(s?.user ?? null);
    storeSessionInStorage(s);
  }, []);

  // ── Refresh with exponential back-off ─────────────────────────────────────

  const refreshWithRetry = useCallback(
    async (attempt = 0): Promise<Session | null> => {
      try {
        const refreshed = await providerRef.current.refreshSession();
        if (refreshed) {
          applySession(refreshed);
          return refreshed;
        }
        // Provider returned null — session is truly gone
        applySession(null);
        if (typeof window !== "undefined") {
          window.dispatchEvent(new CustomEvent("auth:unauthorized"));
        }
        return null;
      } catch {
        if (attempt < MAX_REFRESH_RETRIES) {
          // Exponential back-off: 300ms → 600ms → 1200ms
          await new Promise((r) =>
            setTimeout(r, 300 * Math.pow(2, attempt)),
          );
          return refreshWithRetry(attempt + 1);
        }
        applySession(null);
        if (typeof window !== "undefined") {
          window.dispatchEvent(new CustomEvent("auth:unauthorized"));
        }
        return null;
      }
    },
    [applySession],
  );

  const wrappedRefreshSession = useCallback(async (): Promise<Session | null> => {
    if (isRefreshingRef.current) return sessionRef.current ?? null;
    isRefreshingRef.current = true;
    try {
      return await refreshWithRetry();
    } finally {
      isRefreshingRef.current = false;
    }
  }, [refreshWithRetry]);

  // ── Proactive token auto-refresh timer ────────────────────────────────────

  useEffect(() => {
    if (!session) return;
    const expiresAt =
      (session as Record<string, any>).expiresAt ??
      (session as Record<string, any>).expires_at;
    if (!expiresAt) return;

    const expiresAtMs =
      typeof expiresAt === "number"
        ? expiresAt * 1000 // Unix seconds → ms
        : new Date(expiresAt as string).getTime();

    const delay = expiresAtMs - Date.now() - REFRESH_BUFFER_MS;
    if (delay <= 0) {
      wrappedRefreshSession();
      return;
    }

    const timerId = window.setTimeout(() => {
      wrappedRefreshSession();
    }, delay);

    return () => window.clearTimeout(timerId);
  }, [session, wrappedRefreshSession]);

  // ── Initialize (load session on mount) ────────────────────────────────────

  useEffect(() => {
    let cancelled = false;

    const initializeAuth = async () => {
      try {
        // Optimistic hydration from localStorage
        const storedSession = getSessionFromStorage();
        if (storedSession && !cancelled) {
          setSession(storedSession);
          setUser(storedSession.user);
        }

        // Verify against the auth provider (source of truth)
        const currentSession = await providerRef.current.getSession();
        if (cancelled) return;

        if (
          currentSession &&
          (!storedSession ||
            storedSession.accessToken !== currentSession.accessToken)
        ) {
          applySession(currentSession);
        } else if (!currentSession && storedSession) {
          // Provider has no session — clear stale localStorage
          storeSessionInStorage(null);
          if (!cancelled) {
            setSession(null);
            setUser(null);
          }
        }
      } catch {
        // Non-fatal — user will be treated as logged out
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    };

    initializeAuth();
    return () => {
      cancelled = true;
    };
  }, [applySession]);

  // ── Auth state change listener ────────────────────────────────────────────

  useEffect(() => {
    const { unsubscribe } = providerRef.current.onAuthStateChange(
      (newSession: Session | null) => {
        applySession(newSession);
      },
    );
    return unsubscribe;
  }, [applySession]);

  // ── Cross-tab synchronization ─────────────────────────────────────────────

  useEffect(() => {
    if (typeof window === "undefined") return;

    const handleStorageChange = (event: StorageEvent) => {
      if (event.key !== AUTH_STORAGE_KEY) return;

      const newSession = getSessionFromStorage();

      if (!newSession) {
        setSession(null);
        setUser(null);
        window.dispatchEvent(new CustomEvent("auth:unauthorized"));
      } else {
        const currentToken = session?.accessToken;
        const newToken = newSession.accessToken;
        if (currentToken !== newToken) {
          setSession(newSession);
          setUser(newSession.user);
        }
      }
    };

    const handleUnauthorized = () => {
      setSession(null);
      setUser(null);
      storeSessionInStorage(null);
    };

    window.addEventListener("storage", handleStorageChange);
    window.addEventListener("auth:unauthorized", handleUnauthorized);

    return () => {
      window.removeEventListener("storage", handleStorageChange);
      window.removeEventListener("auth:unauthorized", handleUnauthorized);
    };
  }, [session?.accessToken]);

  // ── Wrapped auth operations ───────────────────────────────────────────────

  const wrappedSignIn = useCallback(async (credentials: AuthCredentials) => {
    const result = await providerRef.current.signIn(credentials);
    if (result.session) {
      applySession(result.session);
    }
    return result;
  }, [applySession]);

  const wrappedSignUp = useCallback(async (credentials: AuthCredentials) => {
    const result = await providerRef.current.signUp(credentials);
    if (result.session) {
      applySession(result.session);
    }
    return result;
  }, [applySession]);

  const wrappedSignInWithGoogle = useCallback(async () => {
    const result = await providerRef.current.signInWithGoogle();
    if (result.session) {
      applySession(result.session);
    }
    return result;
  }, [applySession]);

  const wrappedSignOut = useCallback(async () => {
    const result = await providerRef.current.signOut();
    applySession(null);
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("auth:unauthorized"));
    }
    return result;
  }, [applySession]);

  const wrappedUpdatePassword = useCallback(
    async (payload: { currentPassword: string; newPassword: string }) => {
      return providerRef.current.updatePassword(payload);
    },
    [],
  );

  const wrappedUpdateUser = useCallback(async (attributes: Partial<User>) => {
    const result = await providerRef.current.updateUser(attributes);
    if (result.user) {
      setUser(result.user);
      if (session) {
        const updatedSession = { ...session, user: result.user };
        setSession(updatedSession);
        storeSessionInStorage(updatedSession);
      }
    }
    return result;
  }, [session]);

  // ── Context value ─────────────────────────────────────────────────────────

  const value: AuthContextProps = {
    session,
    user,
    isLoading,
    isAuthenticated: !!session?.accessToken,
    refreshSession: wrappedRefreshSession,
    signIn: wrappedSignIn,
    signUp: wrappedSignUp,
    signInWithGoogle: wrappedSignInWithGoogle,
    signOut: wrappedSignOut,
    resetPassword: providerRef.current.resetPassword.bind(providerRef.current),
    updatePassword: wrappedUpdatePassword,
    updateUser: wrappedUpdateUser,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// ─── Hook ─────────────────────────────────────────────────────────────────────

export function useAuthContext(): AuthContextProps {
  const context = useContext(AuthContext);

  if (context === undefined) {
    throw new Error("useAuthContext must be used within an AuthProvider");
  }

  return context;
}
