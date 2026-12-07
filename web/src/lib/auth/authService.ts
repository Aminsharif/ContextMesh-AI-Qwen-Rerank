import {
  type AuthCredentials,
  type AuthError,
  type Session,
  type User,
  type AuthStateChangeCallback,
} from "./types";
import { getApiBaseUrl, getAuthApiBaseUrl } from "@/lib/utils";

const ACCESS_TOKEN_KEY = "access_token";
const REFRESH_TOKEN_KEY = "refresh_access_token";
const EXPIRES_AT_KEY = "expires_at";
const ROLE_KEY = "user_role";
const USER_KEY = "auth_user";
const SESSION_KEY = "auth_session";

let currentSession: Session | null = null;
const listeners = new Set<AuthStateChangeCallback>();
let refreshPromise: Promise<Session | null> | null = null;

// Workspace ID injected by WorkspaceProvider so every fetch carries the header.
let _currentWorkspaceId: string | null = null;

export function setCurrentWorkspaceId(id: string | null): void {
  _currentWorkspaceId = id;
}

export function getCurrentWorkspaceId(): string | null {
  return _currentWorkspaceId;
}

function parseExpiresAt(raw: string | null | undefined): number | null {
  if (!raw) return null;
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : null;
}

export function isTokenExpired(
  expiresAt?: number | null,
  bufferSeconds = 30,
): boolean {
  if (!expiresAt) return false;
  const now = Math.floor(Date.now() / 1000);
  return expiresAt <= now + bufferSeconds;
}

function setCookie(name: string, value: string, maxAgeSeconds: number) {
  if (typeof document === "undefined") return;
  const secure = window.location.protocol === "https:";
  const parts = [
    `${name}=${encodeURIComponent(value)}`,
    "path=/",
    `max-age=${maxAgeSeconds}`,
    "SameSite=Lax",
  ];
  if (secure) {
    parts.push("Secure");
  }
  document.cookie = parts.join("; ");
}

function deleteCookie(name: string) {
  if (typeof document === "undefined") return;
  document.cookie = `${name}=; path=/; max-age=0`;
}

function getCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const cookies = document.cookie ? document.cookie.split("; ") : [];
  for (const cookie of cookies) {
    const [key, ...rest] = cookie.split("=");
    if (key === name) {
      return decodeURIComponent(rest.join("="));
    }
  }
  return null;
}

function notify(session: Session | null) {
  for (const listener of listeners) {
    listener(session);
  }
}

function sanitizeUserForStorage(user: User | null): User | null {
  if (!user) return null;
  const avatarUrl = user.avatarUrl?.trim();
  if (!avatarUrl) return user;
  if (avatarUrl.startsWith("data:") || avatarUrl.length > 2048) {
    return { ...user, avatarUrl: null };
  }
  return user;
}

function storeUser(user: User | null) {
  if (typeof window === "undefined") return;
  const sanitized = sanitizeUserForStorage(user);
  if (!sanitized) {
    window.localStorage.removeItem(USER_KEY);
    return;
  }
  window.localStorage.setItem(USER_KEY, JSON.stringify(sanitized));
}

function loadUser(): User | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

function storeSession(session: Session | null) {
  if (typeof window === "undefined") return;
  if (!session || !session.accessToken) {
    window.localStorage.removeItem(SESSION_KEY);
    return;
  }
  const sanitizedUser = sanitizeUserForStorage(session.user || null);
  const toStore: Session = {
    user: sanitizedUser,
    accessToken: session.accessToken,
    refreshToken: session.refreshToken,
    expiresAt: session.expiresAt,
  };
  window.localStorage.setItem(SESSION_KEY, JSON.stringify(toStore));
}

function loadSession(): Session | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(SESSION_KEY);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Session;
    if (!parsed.accessToken) return null;
    if (parsed.expiresAt === 0 || !Number.isFinite(parsed.expiresAt)) {
      parsed.expiresAt = undefined;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function getClientSessionSnapshot(): Session | null {
  if (typeof window === "undefined") return null;

  const stored = loadSession();
  if (
    stored?.accessToken &&
    (!stored.expiresAt || !isTokenExpired(stored.expiresAt))
  ) {
    return stored;
  }

  const accessToken = getCookie(ACCESS_TOKEN_KEY);
  const refreshToken = getCookie(REFRESH_TOKEN_KEY);
  const expiresAt = parseExpiresAt(getCookie(EXPIRES_AT_KEY));

  if (!accessToken || !expiresAt || isTokenExpired(expiresAt)) {
    return null;
  }

  const user = loadUser();

  return {
    user,
    accessToken,
    refreshToken,
    expiresAt,
  };
}

function computeMaxAge(expiresAt?: number | null): number {
  if (!expiresAt) {
    return 60 * 60 * 24 * 7;
  }
  const now = Math.floor(Date.now() / 1000);
  const remaining = expiresAt - now;
  return remaining > 0 ? remaining : 0;
}

function setSessionInternal(session: Session | null) {
  currentSession = session;

  if (!session || !session.accessToken) {
    deleteCookie(ACCESS_TOKEN_KEY);
    deleteCookie(REFRESH_TOKEN_KEY);
    deleteCookie(EXPIRES_AT_KEY);
    deleteCookie(ROLE_KEY);
    storeUser(null);
    storeSession(null);
    notify(null);
    return;
  }

  const maxAge = computeMaxAge(session.expiresAt);

  setCookie(ACCESS_TOKEN_KEY, session.accessToken, maxAge);

  if (session.refreshToken) {
    setCookie(REFRESH_TOKEN_KEY, session.refreshToken, 60 * 60 * 24 * 30);
  } else {
    deleteCookie(REFRESH_TOKEN_KEY);
  }

  if (session.expiresAt) {
    setCookie(EXPIRES_AT_KEY, String(session.expiresAt), maxAge);
  } else {
    deleteCookie(EXPIRES_AT_KEY);
  }

  const role =
    session.user?.role ??
    session.user?.roles?.[0]?.name ??
    (session.user?.metadata as { role?: string | null } | undefined)?.role ??
    null;

  if (role) {
    setCookie(ROLE_KEY, role, maxAge);
  } else {
    deleteCookie(ROLE_KEY);
  }

  const storageUser = sanitizeUserForStorage(session.user || null);
  storeUser(storageUser);
  storeSession({ ...session, user: storageUser });
  notify(session);
}

export function updateStoredUser(user: User | null) {
  if (!user) return;
  const session = loadSession();
  if (session) {
    setSessionInternal({ ...session, user });
    return;
  }
  storeUser(user);
}

function formatError(error: any): AuthError {
  if (!error) {
    return { message: "An unknown error occurred" };
  }
  if (typeof error === "string") {
    return { message: error };
  }
  if ("message" in error) {
    return {
      message: (error as any).message || "An unknown error occurred",
      status: (error as any).status,
      code: (error as any).code,
    };
  }
  return { message: "An unknown error occurred" };
}

type ApiResponse<T> = {
  success?: boolean;
  message?: string;
  data?: T;
};

function normalizeExpiresAt(value: unknown): number | null {
  if (!value) return null;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return null;
    return value > 1e12 ? Math.floor(value / 1000) : value;
  }
  if (value instanceof Date) {
    const time = value.getTime();
    return Number.isFinite(time) ? Math.floor(time / 1000) : null;
  }
  if (typeof value === "string") {
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) ? Math.floor(parsed / 1000) : null;
  }
  return null;
}

async function callAuthApi<TResponse>(
  path: string,
  options: RequestInit,
): Promise<{ data: TResponse | null; error: AuthError | null }> {
  try {
    const response = await fetch(`${getAuthApiBaseUrl()}${path}`, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      credentials: "include",
    });

    const isJson =
      response.headers.get("content-type")?.includes("application/json");
    const body = isJson ? await response.json() : null;
    const normalized = body as ApiResponse<TResponse> | null;

    if (!response.ok) {
      const message =
        (normalized as any)?.message ||
        (normalized as any)?.error ||
        `Request failed with status ${response.status}`;
      return {
        data: null,
        error: {
          message,
          status: response.status,
        },
      };
    }

    if (normalized && typeof normalized === "object") {
      if (normalized.success === false) {
        return {
          data: null,
          error: {
            message: normalized.message || "Request failed",
            status: response.status,
          },
        };
      }
      if ("data" in normalized) {
        return { data: (normalized.data ?? null) as TResponse | null, error: null };
      }
    }

    return { data: body as TResponse, error: null };
  } catch (error) {
    return { data: null, error: formatError(error) };
  }
}

export async function signup(
  credentials: AuthCredentials,
): Promise<{
  user: User | null;
  session: Session | null;
  error: AuthError | null;
}> {
  const { data, error } = await callAuthApi<{
    user_id: string;
    email: string;
    username: string;
  }>("/register", {
    method: "POST",
    body: JSON.stringify({
      email: credentials.email,
      username: credentials.email,
      password: credentials.password,
      full_name: (credentials.metadata as { name?: string | null } | undefined)
        ?.name ?? null,
    }),
  });

  if (error || !data) {
    setSessionInternal(null);
    return { user: null, session: null, error };
  }

  return {
    user: {
      id: data.user_id,
      email: data.email,
      username: data.username,
    },
    session: null,
    error: null,
  };
}

export async function login(
  credentials: AuthCredentials,
): Promise<{
  user: User | null;
  session: Session | null;
  error: AuthError | null;
}> {
  const { data, error } = await callAuthApi<{
    tokens: {
      access_token: string;
      refresh_token?: string;
      access_expires_at: string | number;
      refresh_expires_at?: string | number;
    };
    user: {
      id: string;
      email: string | null;
      username: string | null;
      role?: string | null;
      full_name?: string | null;
      profile_image?: string | null;
    };
  }>("/login", {
    method: "POST",
    body: JSON.stringify({
      email: credentials.email,
      password: credentials.password,
    }),
  });

  if (error || !data) {
    setSessionInternal(null);
    return { user: null, session: null, error };
  }

  const user: User = {
    id: data.user.id,
    email: data.user.email,
    username: data.user.username,
    role: data.user.role ?? null,
    displayName: data.user.full_name ?? null,
    avatarUrl: data.user.profile_image ?? null,
  };
  const expiresAt = normalizeExpiresAt(data.tokens.access_expires_at);
  const session: Session = {
    user,
    accessToken: data.tokens.access_token,
    refreshToken: data.tokens.refresh_token ?? undefined,
    expiresAt: expiresAt ?? undefined,
  };

  setSessionInternal(session);

  return {
    user: session.user,
    session,
    error: null,
  };
}

export async function logout(): Promise<{ error: AuthError | null }> {
  const refreshToken =
    currentSession?.refreshToken || getCookie(REFRESH_TOKEN_KEY);

  await callAuthApi<unknown>("/logout", {
    method: "POST",
    body: refreshToken
      ? JSON.stringify({ refresh_token: refreshToken })
      : undefined,
  });

  setSessionInternal(null);

  if (typeof window !== "undefined") {
    window.location.href = "/login";
  }

  return { error: null };
}

export async function requestPasswordReset(
  email: string,
): Promise<{ error: AuthError | null }> {
  const { error } = await callAuthApi<Record<string, never>>(
    "/forgot-password/send-email",
    {
      method: "POST",
      body: JSON.stringify({ email }),
    },
  );
  return { error };
}

export async function confirmPasswordReset(
  token: string,
  newPassword: string,
): Promise<{ error: AuthError | null }> {
  const { error } = await callAuthApi<Record<string, never>>(
    "/password-reset/confirm",
    {
      method: "POST",
      body: JSON.stringify({ token, new_password: newPassword }),
    },
  );
  return { error };
}

export async function updateUserProfile(
  attributes: Partial<User>,
): Promise<{ user: User | null; error: AuthError | null }> {
  const response = await authenticatedFetch(
    `${getApiBaseUrl()}/api/v1/user/me`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        full_name: attributes.displayName ?? null,
        profile_image: attributes.avatarUrl ?? null,
      }),
    },
  );

  if (!response.ok) {
    const message = await response
      .json()
      .then((body) => (body as { message?: string | null } | null)?.message)
      .catch(() => null);
    return {
      user: null,
      error: {
        message: message || `Request failed with status ${response.status}`,
        status: response.status,
      },
    };
  }

  const body = (await response.json()) as ApiResponse<{
    id: string;
    email: string | null;
    username: string | null;
    role?: string | null;
    full_name?: string | null;
    profile_image?: string | null;
  }>;
  const data = body?.data;

  if (!data) {
    return {
      user: null,
      error: { message: "Request failed" },
    };
  }

  const user: User = {
    id: data.id,
    email: data.email,
    username: data.username,
    role: data.role ?? null,
    displayName: data.full_name ?? null,
    avatarUrl: data.profile_image ?? null,
  };

  updateStoredUser(user);

  return {
    user,
    error: null,
  };
}

export async function uploadProfileImage(
  file: File,
): Promise<{ user: User | null; error: AuthError | null }> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await authenticatedFetch(
    `${getApiBaseUrl()}/api/v1/user/me/profile-image`,
    {
      method: "POST",
      body: formData,
    },
  );

  if (!response.ok) {
    const message = await response
      .json()
      .then((body) => (body as { message?: string | null } | null)?.message)
      .catch(() => null);
    return {
      user: null,
      error: {
        message: message || `Request failed with status ${response.status}`,
        status: response.status,
      },
    };
  }

  const body = (await response.json()) as ApiResponse<{
    id: string;
    email: string | null;
    username: string | null;
    role?: string | null;
    full_name?: string | null;
    profile_image?: string | null;
  }>;
  const data = body?.data;

  if (!data) {
    return {
      user: null,
      error: { message: "Request failed" },
    };
  }

  const user: User = {
    id: data.id,
    email: data.email,
    username: data.username,
    role: data.role ?? null,
    displayName: data.full_name ?? null,
    avatarUrl: data.profile_image ?? null,
  };

  updateStoredUser(user);

  return { user, error: null };
}

export async function updatePasswordWithCurrent(
  payload: {
    currentPassword: string;
    newPassword: string;
  },
): Promise<{ error: AuthError | null }> {
  const response = await authenticatedFetch(
    `${getApiBaseUrl()}/api/v1/user/me/password`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        current_password: payload.currentPassword,
        new_password: payload.newPassword,
      }),
    },
  );

  if (response.ok) {
    return { error: null };
  }

  const message = await response
    .json()
    .then((body) => (body as { message?: string | null } | null)?.message)
    .catch(() => null);

  return {
    error: {
      message: message || `Request failed with status ${response.status}`,
      status: response.status,
    },
  };
}

async function refreshWithApi(
  refreshToken: string,
): Promise<Session | null> {
  const { data, error } = await callAuthApi<{
    access_token: string;
    refresh_token?: string;
    access_expires_at: string | number;
    refresh_expires_at?: string | number;
  }>("/refresh", {
    method: "POST",
    body: JSON.stringify({
      refresh_token: refreshToken,
    }),
  });

  if (error || !data) {
    setSessionInternal(null);
    return null;
  }

  const existingUser = currentSession?.user || loadUser();

  const expiresAt = normalizeExpiresAt(data.access_expires_at);
  const newSession: Session = {
    user: existingUser || null,
    accessToken: data.access_token,
    refreshToken: data.refresh_token ?? refreshToken,
    expiresAt: expiresAt ?? undefined,
  };

  setSessionInternal(newSession);

  return newSession;
}

export function getAccessToken(): string | null {
  if (currentSession?.accessToken) return currentSession.accessToken;
  const cookieToken = getCookie(ACCESS_TOKEN_KEY);
  if (cookieToken) return cookieToken;
  const stored = loadSession();
  return stored?.accessToken || null;
}

export async function getSession(): Promise<Session | null> {
  if (currentSession && !isTokenExpired(currentSession.expiresAt)) {
    return currentSession;
  }

  const stored = loadSession();
  if (
    stored?.accessToken &&
    (!stored.expiresAt || !isTokenExpired(stored.expiresAt))
  ) {
    setSessionInternal(stored);
    return stored;
  }

  const accessToken = getCookie(ACCESS_TOKEN_KEY);
  const refreshToken = getCookie(REFRESH_TOKEN_KEY);
  const expiresAt = parseExpiresAt(getCookie(EXPIRES_AT_KEY));

  if (stored?.accessToken && !accessToken && !expiresAt) {
    setSessionInternal(stored);
    return stored;
  }

  if (!accessToken || !expiresAt) {
    setSessionInternal(null);
    return null;
  }

  const user = loadUser();
  const session: Session = {
    user,
    accessToken,
    refreshToken: refreshToken || undefined,
    expiresAt,
  };

  if (!isTokenExpired(expiresAt)) {
    setSessionInternal(session);
    return session;
  }

  if (!refreshToken) {
    setSessionInternal(null);
    return null;
  }

  return refreshIfNeeded();
}

export async function refreshIfNeeded(): Promise<Session | null> {
  const stored = loadSession();
  const cookieAccessToken = getCookie(ACCESS_TOKEN_KEY);
  const cookieRefreshToken = getCookie(REFRESH_TOKEN_KEY);
  const cookieExpiresAt = parseExpiresAt(getCookie(EXPIRES_AT_KEY));

  const refreshToken = cookieRefreshToken || stored?.refreshToken || null;
  const expiresAt =
    cookieExpiresAt ?? (stored?.expiresAt ?? null);
  const accessToken = cookieAccessToken || stored?.accessToken || null;
  const user = loadUser();

  if (accessToken && (!expiresAt || !isTokenExpired(expiresAt))) {
    const session: Session = {
      user,
      accessToken,
      refreshToken: refreshToken || undefined,
      expiresAt: expiresAt ?? undefined,
    };
    setSessionInternal(session);
    return session;
  }

  if (!refreshToken) {
    if (accessToken) {
      const session: Session = {
        user,
        accessToken,
        refreshToken: undefined,
        expiresAt: expiresAt ?? undefined,
      };
      setSessionInternal(session);
      return session;
    }
    setSessionInternal(null);
    return null;
  }

  if (refreshPromise) {
    return refreshPromise;
  }

  refreshPromise = refreshWithApi(refreshToken).finally(() => {
    refreshPromise = null;
  });

  return refreshPromise;
}

export async function forceRefresh(): Promise<Session | null> {
  const stored = loadSession();
  const refreshToken =
    currentSession?.refreshToken ||
    getCookie(REFRESH_TOKEN_KEY) ||
    stored?.refreshToken ||
    null;
  if (!refreshToken) {
    setSessionInternal(null);
    return null;
  }
  return refreshWithApi(refreshToken);
}

export async function getCurrentUser(): Promise<User | null> {
  const session = await getSession();
  return session?.user || null;
}

export function onAuthStateChange(callback: AuthStateChangeCallback) {
  listeners.add(callback);
  callback(currentSession);
  return {
    unsubscribe: () => {
      listeners.delete(callback);
    },
  };
}

export async function authenticatedFetch(
  input: RequestInfo | URL,
  init: RequestInit = {},
): Promise<Response> {
  let session = await refreshIfNeeded();
  let token = session?.accessToken || getAccessToken();
  const requestId =
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : Math.random().toString(36).slice(2);

  const withAuthHeaders = (headers: HeadersInit | undefined): HeadersInit => {
    const base: Record<string, string> = {};
    if (headers instanceof Headers) {
      headers.forEach((value, key) => {
        base[key] = value;
      });
    } else if (Array.isArray(headers)) {
      for (const [key, value] of headers) {
        base[key] = value as string;
      }
    } else if (headers) {
      Object.assign(base, headers as Record<string, string>);
    }
    if (token) {
      base.Authorization = `Bearer ${token}`;
      base["X-Access-Token"] = token;
    } else {
      delete base.Authorization;
      delete base["X-Access-Token"];
    }
    base["X-Request-ID"] = requestId;
    if (_currentWorkspaceId) {
      base["X-Workspace-Id"] = _currentWorkspaceId;
    }
    return base;
  };

  const makeRequest = () =>
    fetch(input, {
      ...init,
      credentials: init.credentials ?? "include",
      headers: withAuthHeaders(init.headers),
    });

  let response = await makeRequest();

  // Emit a quota-exceeded event so the WorkspaceProvider / toast layer can surface it.
  if (response.status === 429) {
    response
      .clone()
      .json()
      .then((body) => {
        if (typeof window !== "undefined") {
          window.dispatchEvent(
            new CustomEvent("quota:exceeded", {
              detail: {
                reason: (body as Record<string, unknown>)?.code ?? "quota_exceeded",
                message: (body as Record<string, unknown>)?.message ?? "Rate limit exceeded",
                requestId,
                workspaceId: _currentWorkspaceId,
              },
            }),
          );
        }
      })
      .catch(() => {
        if (typeof window !== "undefined") {
          window.dispatchEvent(
            new CustomEvent("quota:exceeded", {
              detail: { reason: "quota_exceeded", requestId, workspaceId: _currentWorkspaceId },
            }),
          );
        }
      });
    return response;
  }

  if (response.status !== 401 && response.status !== 403) {
    return response;
  }

  const isAuthExpired = async () => {
    if (response.status !== 401 && response.status !== 403) return false;
    const detail = await response
      .clone()
      .json()
      .then((body) => (body as { detail?: string | null } | null)?.detail ?? null)
      .catch(() => null);
    const wwwAuthenticate = response.headers.get("WWW-Authenticate");
    const text = detail
      ? null
      : await response
          .clone()
          .text()
          .then((body) => body || null)
          .catch(() => null);
    const hasExpiredText =
      detail?.toLowerCase().includes("access token expired") ??
      text?.toLowerCase().includes("access token expired") ??
      false;
    const localExpired = session?.expiresAt
      ? isTokenExpired(session.expiresAt)
      : false;
    return (
      hasExpiredText ||
      (wwwAuthenticate?.toLowerCase().includes("access token expired") ?? false) ||
      localExpired
    );
  };

  const hasRefreshToken =
    Boolean(session?.refreshToken) ||
    Boolean(getCookie(REFRESH_TOKEN_KEY)) ||
    Boolean(loadSession()?.refreshToken);

  if (!hasRefreshToken && !(await isAuthExpired())) {
    return response;
  }

  session = await forceRefresh();
  token = session?.accessToken || null;

  if (!token) {
    await logout();
    return response;
  }

  response = await fetch(input, {
    ...init,
    credentials: init.credentials ?? "include",
    headers: withAuthHeaders(init.headers),
  });

  if (response.status === 401) {
    await logout();
  }

  return response;
}


