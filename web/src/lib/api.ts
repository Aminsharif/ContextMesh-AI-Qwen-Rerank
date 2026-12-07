import { getApiBaseUrl } from "@/lib/utils";
import { authenticatedFetch } from "@/lib/auth/authService";

const baseUrl = getApiBaseUrl();
const ingestBase = `${baseUrl}/api/v1/ingest/documents`;
const adminUsersBase = `${baseUrl}/api/v1/user`;
const llmProvidersBase = `${baseUrl}/api/v1/llm/providers`;
const llmModelsBase = `${baseUrl}/api/v1/llm/models`;
const llmSettingsBase = `${baseUrl}/api/v1/llm/settings`;
const llmUsageBase = `${baseUrl}/api/v1/llm/usage`;
const llmVectorStoresBase = `${baseUrl}/api/v1/vector-stores`;
const retrievalBase = `${baseUrl}/api/v1/retrieval`;
const apiKeysBase = `${baseUrl}/api/v1/auth/api-keys`;
const billingBase = `${baseUrl}/api/v1/billing`;
const accountBase = `${baseUrl}/api/v1/account`;
const invitesBase = `${baseUrl}/api/v1/invites`;
const rolesBase = `${baseUrl}/api/v1/roles`;
const plansBase = `${baseUrl}/api/v1/plans`;

type ApiResponseEnvelope<T> = {
  success?: boolean;
  message?: string;
  data?: T;
  meta?: unknown;
  errors?: unknown;
};

const parseErrorMessage = async (response: Response, fallback: string) => {
  let message = fallback;
  try {
    const payload = (await response.json()) as ApiResponseEnvelope<unknown>;
    if (payload?.message) {
      message = payload.message;
    }
  } catch {
    message = fallback;
  }
  return message;
};

const parseResponseData = async <T>(response: Response) => {
  const payload = (await response.json()) as ApiResponseEnvelope<T> | T;
  if (
    payload &&
    typeof payload === "object" &&
    "success" in payload &&
    "data" in payload
  ) {
    return (payload as ApiResponseEnvelope<T>).data as T;
  }
  return payload as T;
};

export const ingestionApi = {
  upload: async (file: File) => {
    const data = new FormData();
    data.append("file", file);
    const response = await authenticatedFetch(ingestBase, {
      method: "POST",
      body: data,
    });
    if (!response.ok) {
      let message = "Failed to upload file";
      try {
        const payload = (await response.json()) as { message?: string };
        if (payload?.message) {
          message = payload.message;
        }
      } catch {
        message = "Failed to upload file";
      }
      throw new Error(message);
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  fetch: async (params?: Record<string, string | number | undefined>) => {
    const searchParams = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([key, value]) => {
        if (value === undefined || value === null || value === "") return;
        searchParams.set(key, String(value));
      });
    }
    const query = searchParams.toString();
    const response = await authenticatedFetch(
      `${ingestBase}${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error("Failed to fetch documents");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  ingestUrl: async (payload: { url: string; name?: string }) => {
    const response = await authenticatedFetch(
      `${ingestBase}/ingest`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
      },
    );
    if (!response.ok) {
      throw new Error("Failed to ingest URL");
    }
    const data = await response.json();
    return (data as { data?: unknown })?.data ?? data;
  },
  reindex: async (id: string) => {
    const response = await authenticatedFetch(
      `${ingestBase}/${id}/reindex`,
      {
        method: "POST",
      },
    );
    if (!response.ok) {
      throw new Error("Failed to reindex document");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  promote: async (id: string, targetVersionId: string) => {
    const response = await authenticatedFetch(
      `${ingestBase}/${id}/promote/${targetVersionId}`,
      {
        method: "POST",
      },
    );
    if (!response.ok) {
      throw new Error("Failed to promote document version");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  status: async (id: string) => {
    const response = await authenticatedFetch(`${ingestBase}/${id}/status`, {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error("Failed to load document status");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  versions: async (id: string) => {
    const response = await authenticatedFetch(`${ingestBase}/${id}/versions`, {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error("Failed to load document versions");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  stats: async () => {
    const response = await authenticatedFetch(`${ingestBase}/stats`, {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error("Failed to load document stats");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  rename: async (id: string, fileName: string) => {
    const response = await authenticatedFetch(
      `${ingestBase}/${id}/rename`,
      {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ file_name: fileName }),
      },
    );
    if (!response.ok) {
      throw new Error("Failed to rename document");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  delete: async (id: string) => {
    const response = await authenticatedFetch(`${ingestBase}/${id}`, {
      method: "DELETE",
    });
    if (!response.ok) {
      throw new Error("Failed to delete document");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
};

export const adminUsersApi = {
  list: async (params?: Record<string, string | number | undefined>) => {
    const searchParams = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([key, value]) => {
        if (value === undefined || value === null || value === "") return;
        searchParams.set(key, String(value));
      });
    }
    const query = searchParams.toString();
    const normalizedBase = adminUsersBase.endsWith("/")
      ? adminUsersBase
      : `${adminUsersBase}/`;
    const response = await authenticatedFetch(
      `${normalizedBase}${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error("Failed to fetch users");
    }
    const payload = await response.json();
    const data = (payload as { data?: unknown })?.data ?? payload;
    const meta = (payload as { meta?: unknown })?.meta ?? {};
    return { data, meta };
  },
  updateStatus: async (id: string, isActive: boolean) => {
    const response = await authenticatedFetch(`${adminUsersBase}/${id}/status`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ is_active: isActive }),
    });
    if (!response.ok) {
      throw new Error("Failed to update user status");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  resetPassword: async (id: string, password: string) => {
    const response = await authenticatedFetch(`${adminUsersBase}/${id}/password`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ password }),
    });
    if (!response.ok) {
      throw new Error("Failed to reset password");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  delete: async (id: string) => {
    const response = await authenticatedFetch(`${adminUsersBase}/${id}`, {
      method: "DELETE",
    });
    if (!response.ok) {
      throw new Error("Failed to delete user");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },

  setRole: async (id: string, role: string) => {
    const response = await authenticatedFetch(`${adminUsersBase}/${id}/role`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to update user role"));
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
};

const buildQuery = (params?: Record<string, string | number | undefined>) => {
  const searchParams = new URLSearchParams();
  if (params) {
    Object.entries(params).forEach(([key, value]) => {
      if (value === undefined || value === null || value === "") return;
      searchParams.set(key, String(value));
    });
  }
  return searchParams.toString();
};

export const llmProvidersApi = {
  list: async (params?: Record<string, string | number | undefined>) => {
    const query = buildQuery(params);
    const response = await authenticatedFetch(
      `${llmProvidersBase}${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error("Failed to fetch LLM providers");
    }
    const payload = await response.json();
    const data = (payload as { data?: unknown })?.data ?? payload;
    const meta = (payload as { meta?: unknown })?.meta ?? {};
    return { data, meta };
  },
  options: async () => {
    const response = await authenticatedFetch(`${llmProvidersBase}/options`, {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error("Failed to fetch LLM provider options");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
  create: async (payload: {
    name: string;
    type: string;
    base_url?: string | null;
    api_key?: string | null;
    is_active: boolean;
  }) => {
    const response = await authenticatedFetch(llmProvidersBase, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("Failed to create LLM provider");
    }
    const body = await response.json();
    return (body as { data?: unknown })?.data ?? body;
  },
  update: async (
    id: string,
    payload: {
      name?: string;
      type?: string;
      base_url?: string | null;
      api_key?: string | null;
      is_active?: boolean;
    },
  ) => {
    const response = await authenticatedFetch(`${llmProvidersBase}/${id}`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("Failed to update LLM provider");
    }
    const body = await response.json();
    return (body as { data?: unknown })?.data ?? body;
  },
  validate: async (payload: {
    name: string;
    api_key?: string | null;
    base_url?: string | null;
  }) => {
    const response = await authenticatedFetch(`${llmProvidersBase}/validate`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      let message = "Failed to validate API key";
      try {
        const body = (await response.json()) as { message?: string };
        if (body?.message) {
          message = body.message;
        }
      } catch {
        message = "Failed to validate API key";
      }
      throw new Error(message);
    }
    const body = await response.json();
    return (body as { data?: unknown })?.data ?? body;
  },
  delete: async (id: string) => {
    const response = await authenticatedFetch(`${llmProvidersBase}/${id}`, {
      method: "DELETE",
    });
    if (!response.ok) {
      throw new Error("Failed to delete LLM provider");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
};

export const llmModelsApi = {
  list: async (params?: Record<string, string | number | undefined>) => {
    const query = buildQuery(params);
    const response = await authenticatedFetch(
      `${llmModelsBase}${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error("Failed to fetch LLM models");
    }
    const payload = await response.json();
    const data = (payload as { data?: unknown })?.data ?? payload;
    const meta = (payload as { meta?: unknown })?.meta ?? {};
    return { data, meta };
  },
  create: async (payload: {
    provider_id: string;
    name: string;
    model: string;
    model_type: string;
    context_size: number;
    input_cost: number;
    output_cost: number;
    embedding_dimension: number | null;
    is_active: boolean;
  }) => {
    const response = await authenticatedFetch(llmModelsBase, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("Failed to create LLM model");
    }
    const body = await response.json();
    return (body as { data?: unknown })?.data ?? body;
  },
  update: async (
    id: string,
    payload: {
      provider_id?: string;
      name?: string;
      model?: string;
      model_type?: string;
      context_size?: number;
      input_cost?: number;
      output_cost?: number;
      embedding_dimension?: number | null;
      is_active?: boolean;
    },
  ) => {
    const response = await authenticatedFetch(`${llmModelsBase}/${id}`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("Failed to update LLM model");
    }
    const body = await response.json();
    return (body as { data?: unknown })?.data ?? body;
  },
  validate: async (payload: {
    provider_id: string;
    model: string;
    model_type: string;
  }) => {
    const response = await authenticatedFetch(`${llmModelsBase}/validate`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      let message = "Failed to validate model";
      try {
        const body = (await response.json()) as { message?: string };
        if (body?.message) {
          message = body.message;
        }
      } catch {
        message = "Failed to validate model";
      }
      throw new Error(message);
    }
    const body = await response.json();
    return (body as { data?: unknown })?.data ?? body;
  },
  delete: async (id: string) => {
    const response = await authenticatedFetch(`${llmModelsBase}/${id}`, {
      method: "DELETE",
    });
    if (!response.ok) {
      throw new Error("Failed to delete LLM model");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
};

export const llmSettingsApi = {
  list: async (params?: Record<string, string | number | undefined>) => {
    const query = buildQuery(params);
    const response = await authenticatedFetch(
      `${llmSettingsBase}${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error("Failed to fetch settings");
    }
    const payload = await response.json();
    const data = (payload as { data?: unknown })?.data ?? payload;
    const meta = (payload as { meta?: unknown })?.meta ?? {};
    return { data, meta };
  },
  create: async (payload: {
    temperature: number;
    max_tokens: number;
    chunk_size: number;
    chunk_overlap: number;
    model_config?: Record<string, unknown> | null;
  }) => {
    const response = await authenticatedFetch(llmSettingsBase, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("Failed to create settings");
    }
    const body = await response.json();
    return (body as { data?: unknown })?.data ?? body;
  },
  update: async (
    id: string,
    payload: {
      temperature?: number;
      max_tokens?: number;
      chunk_size?: number;
      chunk_overlap?: number;
      model_config?: Record<string, unknown> | null;
    },
  ) => {
    const response = await authenticatedFetch(`${llmSettingsBase}/${id}`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("Failed to update settings");
    }
    const body = await response.json();
    return (body as { data?: unknown })?.data ?? body;
  },
  delete: async (id: string) => {
    const response = await authenticatedFetch(`${llmSettingsBase}/${id}`, {
      method: "DELETE",
    });
    if (!response.ok) {
      throw new Error("Failed to delete settings");
    }
    const payload = await response.json();
    return (payload as { data?: unknown })?.data ?? payload;
  },
};

export const llmConfigurationApi = {
  status: async () => {
    const response = await authenticatedFetch(`${baseUrl}/api/v1/llm/configuration/status`, {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error(await parseErrorMessage(response, "Failed to fetch configuration status"));
    }
    return parseResponseData<Record<string, unknown>>(response);
  },
};

export const llmUsageApi = {
  requestTypes: async () => {
    const response = await authenticatedFetch(`${llmUsageBase}/request-types`, {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error(
        await parseErrorMessage(response, "Failed to fetch usage request types"),
      );
    }
    return parseResponseData<string[]>(response);
  },
  analytics: async (params?: { window_days?: number }) => {
    const query = buildQuery({ window_days: params?.window_days });
    const response = await authenticatedFetch(
      `${llmUsageBase}/analytics${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error(await parseErrorMessage(response, "Failed to fetch usage analytics"));
    }
    return parseResponseData<Record<string, unknown>>(response);
  },
  dashboard: async (params?: { window_days?: number }) => {
    const query = buildQuery({ window_days: params?.window_days });
    const response = await authenticatedFetch(
      `${llmUsageBase}/dashboard${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error(await parseErrorMessage(response, "Failed to fetch dashboard usage"));
    }
    return parseResponseData<Record<string, unknown>>(response);
  },
  logs: async (params?: Record<string, string | number | undefined>) => {
    const query = buildQuery(params);
    const response = await authenticatedFetch(
      `${llmUsageBase}/logs${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error(await parseErrorMessage(response, "Failed to fetch usage logs"));
    }
    const payload = (await response.json()) as ApiResponseEnvelope<unknown>;
    const data = payload?.data;
    const meta = payload?.meta ?? {};
    return { data, meta };
  },
  userSummary: async (userId: string) => {
    const response = await authenticatedFetch(`${llmUsageBase}/users/${userId}/summary`, {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error(
        await parseErrorMessage(response, "Failed to fetch user usage summary"),
      );
    }
    return parseResponseData<Record<string, unknown>>(response);
  },
};

export const vectorStoresApi = {
  listChunks: async (params?: Record<string, string | number | undefined>) => {
    const query = buildQuery(params);
    const response = await authenticatedFetch(
      `${llmVectorStoresBase}/chunks${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error(await parseErrorMessage(response, "Failed to fetch vector chunks"));
    }
    const payload = (await response.json()) as ApiResponseEnvelope<unknown>;
    const data = payload?.data;
    const meta = payload?.meta ?? {};
    return { data, meta };
  },
};

export const retrievalApi = {
  logs: async (params?: Record<string, string | number | undefined>) => {
    const query = buildQuery(params);
    const response = await authenticatedFetch(
      `${retrievalBase}/logs${query ? `?${query}` : ""}`,
      {
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new Error(await parseErrorMessage(response, "Failed to fetch retrieval logs"));
    }
    const payload = (await response.json()) as ApiResponseEnvelope<unknown>;
    const data = payload?.data;
    const meta = payload?.meta ?? {};
    return { data, meta };
  },
  hits: async (retrievalLogId: string) => {
    const response = await authenticatedFetch(`${retrievalBase}/logs/${retrievalLogId}/hits`, {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error(await parseErrorMessage(response, "Failed to fetch retrieval log hits"));
    }
    return parseResponseData<Record<string, unknown>[]>(response);
  },
  capacity: async (params?: { tenant_id?: string; window_minutes?: number }) => {
    const query = buildQuery(params);
    const response = await authenticatedFetch(
      `${retrievalBase}/capacity${query ? `?${query}` : ""}`,
      { cache: "no-store" },
    );
    if (!response.ok) {
      throw new Error(
        await parseErrorMessage(response, "Failed to fetch retrieval capacity metrics"),
      );
    }
    return parseResponseData<Record<string, unknown>>(response);
  },
  reliabilityPosture: async (params?: { tenant_id?: string; window_minutes?: number }) => {
    const query = buildQuery(params);
    const response = await authenticatedFetch(
      `${retrievalBase}/reliability/posture${query ? `?${query}` : ""}`,
      { cache: "no-store" },
    );
    if (!response.ok) {
      throw new Error(
        await parseErrorMessage(response, "Failed to fetch retrieval reliability posture"),
      );
    }
    return parseResponseData<Record<string, unknown>>(response);
  },
  runEvaluation: async (payload: {
    tenant_id?: string;
    retrieval_log_ids?: string[];
    date_from?: string;
    date_to?: string;
    limit?: number;
    min_groundedness_score?: number;
    min_citation_coverage_score?: number;
    min_pass_rate?: number;
    require_nonzero_retrieval?: boolean;
  }) => {
    const response = await authenticatedFetch(`${retrievalBase}/evaluation/run`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error(
        await parseErrorMessage(response, "Failed to run retrieval evaluation"),
      );
    }
    return parseResponseData<Record<string, unknown>>(response);
  },
  releaseReadiness: async (payload: {
    tenant_id?: string;
    window_minutes?: number;
    evaluation_limit?: number;
    min_groundedness_score?: number;
    min_citation_coverage_score?: number;
    min_pass_rate?: number;
  }) => {
    const response = await authenticatedFetch(`${retrievalBase}/release/readiness`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error(
        await parseErrorMessage(response, "Failed to generate release readiness report"),
      );
    }
    return parseResponseData<Record<string, unknown>>(response);
  },
};

// ─── Document ACL API ─────────────────────────────────────────────────────────

export interface DocumentAclItem {
  id: string;
  document_id: string;
  tenant_id: string;
  principal_type: "user" | "tenant";
  principal_id: string;
  access_level: string;
  effect: "allow" | "deny";
  is_active: boolean;
  created_at: string;
}

export const documentAclApi = {
  list: async (documentId: string): Promise<DocumentAclItem[]> => {
    const response = await authenticatedFetch(`${ingestBase}/${documentId}/acl`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to fetch ACL"));
    return parseResponseData<DocumentAclItem[]>(response) as Promise<DocumentAclItem[]>;
  },

  create: async (
    documentId: string,
    body: { principal_type: "user" | "tenant"; principal_id: string; tenant_id: string; access_level?: string; effect?: string },
  ): Promise<DocumentAclItem> => {
    const response = await authenticatedFetch(`${ingestBase}/${documentId}/acl`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to create ACL entry"));
    return parseResponseData<DocumentAclItem>(response) as Promise<DocumentAclItem>;
  },

  update: async (
    documentId: string,
    aclId: string,
    body: { access_level?: string; effect?: string },
  ): Promise<DocumentAclItem> => {
    const response = await authenticatedFetch(`${ingestBase}/${documentId}/acl/${aclId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to update ACL entry"));
    return parseResponseData<DocumentAclItem>(response) as Promise<DocumentAclItem>;
  },

  delete: async (documentId: string, aclId: string): Promise<void> => {
    const response = await authenticatedFetch(`${ingestBase}/${documentId}/acl/${aclId}`, {
      method: "DELETE",
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to remove ACL entry"));
  },
};

// ─── Workspace API ────────────────────────────────────────────────────────────

const workspacesBase = `${baseUrl}/api/v1/workspaces`;
const auditBase = `${baseUrl}/api/v1/audit-logs`;

export interface WorkspaceData {
  id: string;
  name: string;
  slug: string;
  description?: string | null;
  logo_url?: string | null;
  default_system_prompt?: string | null;
  default_model?: string | null;
  is_active: boolean;
  created_by?: string | null;
  org_id?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  role: string;
  // Permission keys the current user holds when scoped to this
  // workspace — server-computed, includes the platform/org cascade.
  // Used by `hasPermission()` to drive UI gating without per-route
  // roundtrips. Missing on responses from older servers; treat as `[]`.
  permissions?: string[];
}

export interface WorkspaceMemberData {
  id: string;
  workspace_id: string;
  user_id: string;
  email?: string | null;
  full_name?: string | null;
  username?: string | null;
  role: string;
  invited_by?: string | null;
  created_at?: string | null;
}

export interface QuotaStatus {
  workspace_id: string;
  quotas: {
    embedding_tokens_monthly_limit: number;
    llm_tokens_daily_limit: number;
    queries_daily_limit: number;
    rerank_docs_daily_limit: number;
    storage_bytes_limit: number;
  };
}

export interface WorkspaceInvite {
  id: string;
  workspace_id: string;
  email: string;
  role: string;
  invited_by_user_id: string | null;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
  created_at: string;
  // Only returned on the create response; never on list responses.
  token: string | null;
}

export interface AssignableRole {
  id: string;
  key: string;
  name: string;
  description: string | null;
  is_system: boolean;
}

export const workspaceApi = {
  listMine: async (): Promise<WorkspaceData[]> => {
    const response = await authenticatedFetch(`${workspacesBase}/me`, { cache: "no-store" });
    if (!response.ok) throw new Error("Failed to fetch workspaces");
    return parseResponseData<WorkspaceData[]>(response) as Promise<WorkspaceData[]>;
  },

  list: async (params?: { skip?: number; limit?: number }): Promise<WorkspaceData[]> => {
    const qs = new URLSearchParams();
    if (params?.skip !== undefined) qs.set("skip", String(params.skip));
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    const response = await authenticatedFetch(
      `${workspacesBase}${qs.toString() ? `?${qs}` : ""}`,
      { cache: "no-store" },
    );
    if (!response.ok) throw new Error("Failed to fetch workspaces");
    return parseResponseData<WorkspaceData[]>(response) as Promise<WorkspaceData[]>;
  },

  get: async (id: string): Promise<WorkspaceData> => {
    const response = await authenticatedFetch(`${workspacesBase}/${id}`, { cache: "no-store" });
    if (!response.ok) throw new Error("Workspace not found");
    return parseResponseData<WorkspaceData>(response) as Promise<WorkspaceData>;
  },

  create: async (body: { name: string; slug?: string; description?: string }): Promise<WorkspaceData> => {
    const response = await authenticatedFetch(workspacesBase, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to create workspace"));
    return parseResponseData<WorkspaceData>(response) as Promise<WorkspaceData>;
  },

  update: async (
    id: string,
    body: Partial<Pick<WorkspaceData, "name" | "description" | "logo_url" | "default_system_prompt" | "default_model" | "is_active">>,
  ): Promise<WorkspaceData> => {
    const response = await authenticatedFetch(`${workspacesBase}/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to update workspace"));
    return parseResponseData<WorkspaceData>(response) as Promise<WorkspaceData>;
  },

  delete: async (id: string): Promise<void> => {
    const response = await authenticatedFetch(`${workspacesBase}/${id}`, { method: "DELETE" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to delete workspace"));
  },

  // Members
  listMembers: async (workspaceId: string): Promise<WorkspaceMemberData[]> => {
    const response = await authenticatedFetch(`${workspacesBase}/${workspaceId}/members`, { cache: "no-store" });
    if (!response.ok) throw new Error("Failed to fetch members");
    return parseResponseData<WorkspaceMemberData[]>(response) as Promise<WorkspaceMemberData[]>;
  },

  addMember: async (workspaceId: string, body: { user_id: string; role?: string }): Promise<WorkspaceMemberData> => {
    const response = await authenticatedFetch(`${workspacesBase}/${workspaceId}/members`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to add member"));
    return parseResponseData<WorkspaceMemberData>(response) as Promise<WorkspaceMemberData>;
  },

  updateMember: async (workspaceId: string, userId: string, role: string): Promise<WorkspaceMemberData> => {
    const response = await authenticatedFetch(`${workspacesBase}/${workspaceId}/members/${userId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to update member"));
    return parseResponseData<WorkspaceMemberData>(response) as Promise<WorkspaceMemberData>;
  },

  removeMember: async (workspaceId: string, userId: string): Promise<void> => {
    const response = await authenticatedFetch(`${workspacesBase}/${workspaceId}/members/${userId}`, {
      method: "DELETE",
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to remove member"));
  },

  // Quota status
  getQuotaStatus: async (workspaceId: string): Promise<QuotaStatus> => {
    const response = await authenticatedFetch(`${workspacesBase}/${workspaceId}/quotas/status`, {
      cache: "no-store",
    });
    if (!response.ok) throw new Error("Failed to fetch quota status");
    return parseResponseData<QuotaStatus>(response) as Promise<QuotaStatus>;
  },

  // Find a user by email (workspace admin or platform admin only)
  lookupUserByEmail: async (email: string): Promise<{ id: string; email: string; full_name: string | null; username: string | null }> => {
    const response = await authenticatedFetch(`${workspacesBase}/users/lookup?email=${encodeURIComponent(email)}`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "User not found"));
    return parseResponseData<{ id: string; email: string; full_name: string | null; username: string | null }>(response) as Promise<{ id: string; email: string; full_name: string | null; username: string | null }>;
  },

  // Email-based invites (M4 / B4). `createInvite` returns the raw
  // token exactly once so the UI can show a copyable link in addition
  // to the email that the backend already dispatched.
  listInvites: async (workspaceId: string, includeInactive = false): Promise<WorkspaceInvite[]> => {
    const qs = includeInactive ? "?include_inactive=true" : "";
    const response = await authenticatedFetch(`${workspacesBase}/${workspaceId}/invites${qs}`, {
      cache: "no-store",
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load invites"));
    return parseResponseData<WorkspaceInvite[]>(response);
  },

  createInvite: async (
    workspaceId: string,
    body: { email: string; role: string },
  ): Promise<WorkspaceInvite> => {
    const response = await authenticatedFetch(`${workspacesBase}/${workspaceId}/invites`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to send invite"));
    return parseResponseData<WorkspaceInvite>(response);
  },

  // Workspace-scoped roles a workspace admin can assign — system roles
  // (workspace_admin / editor / viewer) plus any org-custom workspace
  // roles. Used to populate the invite + member role dropdowns.
  listAssignableRoles: async (workspaceId: string): Promise<AssignableRole[]> => {
    const response = await authenticatedFetch(
      `${workspacesBase}/${workspaceId}/assignable-roles`,
      { cache: "no-store" },
    );
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load roles"));
    return parseResponseData<AssignableRole[]>(response);
  },

  revokeInvite: async (workspaceId: string, inviteId: string): Promise<{ revoked: boolean }> => {
    const response = await authenticatedFetch(`${workspacesBase}/${workspaceId}/invites/${inviteId}`, {
      method: "DELETE",
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to revoke invite"));
    return parseResponseData<{ revoked: boolean }>(response);
  },

  // Admin: upsert quota limits for a workspace (platform_admin only)
  upsertQuotas: async (
    workspaceId: string,
    body: {
      queries_daily_limit?: number | null;
      llm_tokens_daily_limit?: number | null;
      embedding_tokens_monthly_limit?: number | null;
      rerank_docs_daily_limit?: number | null;
      storage_bytes_limit?: number | null;
      notes?: string | null;
    },
  ): Promise<Record<string, unknown>> => {
    const response = await authenticatedFetch(`${workspacesBase}/${workspaceId}/quotas`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to update quotas"));
    return parseResponseData<Record<string, unknown>>(response) as Promise<Record<string, unknown>>;
  },
};

// ─── Types ────────────────────────────────────────────────────────────────────

export interface AuditLogEntry {
  id: string;
  actor_user_id: string | null;
  actor_email: string | null;
  target_user_id: string | null;
  target_type: string;
  target_id: string | null;
  action: string;
  ip_address: string | null;
  user_agent: string | null;
  request_id: string | null;
  details: Record<string, unknown> | null;
  reason: string | null;
  created_at: string;
}

export interface AuditLogMeta {
  total: number;
  skip: number;
  limit: number;
}

// ─── Audit API ────────────────────────────────────────────────────────────────

export const auditApi = {
  list: async (params: {
    actor_user_id?: string;
    action?: string;
    target_type?: string;
    target_id?: string;
    start_date?: string;
    end_date?: string;
    skip?: number;
    limit?: number;
  }): Promise<{ data: AuditLogEntry[]; meta: AuditLogMeta }> => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== "") qs.set(k, String(v));
    }
    const response = await authenticatedFetch(`${auditBase}?${qs}`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to fetch audit logs"));
    const envelope = (await response.json()) as ApiResponseEnvelope<AuditLogEntry[]>;
    return {
      data: (envelope.data ?? []) as AuditLogEntry[],
      meta: (envelope.meta ?? { total: 0, skip: 0, limit: 50 }) as AuditLogMeta,
    };
  },

  listActions: async (): Promise<string[]> => {
    const response = await authenticatedFetch(`${auditBase}/actions`, { cache: "no-store" });
    if (!response.ok) throw new Error("Failed to fetch audit actions");
    const envelope = (await response.json()) as ApiResponseEnvelope<string[]>;
    return (envelope.data ?? []) as string[];
  },
};

export type ApiKeyRow = {
  id: string;
  name: string;
  masked_key: string;
  scopes: string;
  rate_limit_per_sec: number | null;
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string;
};

export type ApiKeyCreated = ApiKeyRow & { secret: string };

export const apiKeysApi = {
  list: async (): Promise<ApiKeyRow[]> => {
    const response = await authenticatedFetch(apiKeysBase, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load API keys"));
    return parseResponseData<ApiKeyRow[]>(response);
  },
  create: async (payload: {
    name: string;
    scopes?: string;
    rate_limit_per_sec?: number | null;
  }): Promise<ApiKeyCreated> => {
    const response = await authenticatedFetch(apiKeysBase, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: payload.name,
        scopes: payload.scopes ?? "",
        rate_limit_per_sec: payload.rate_limit_per_sec ?? null,
      }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to create API key"));
    return parseResponseData<ApiKeyCreated>(response);
  },
  revoke: async (id: string): Promise<void> => {
    const response = await authenticatedFetch(`${apiKeysBase}/${id}`, { method: "DELETE" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to revoke API key"));
  },
};

// ─── Invite accept (public-ish) ──────────────────────────────────────────────

export type PendingInviteForUser = {
  id: string;
  workspace_id: string;
  email: string;
  role: string;
  expires_at: string | null;
  created_at: string | null;
};

export const invitesApi = {
  // Called by the /invite/[token] page once we have an authenticated
  // session. The endpoint requires auth — frontend handles the
  // "log in / sign up first" routing.
  accept: async (token: string): Promise<{ workspace_id: string; role: string; message: string }> => {
    const response = await authenticatedFetch(`${invitesBase}/accept`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to accept invite"));
    return parseResponseData<{ workspace_id: string; role: string; message: string }>(response);
  },

  mine: async (): Promise<PendingInviteForUser[]> => {
    const response = await authenticatedFetch(`${invitesBase}/mine`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load invites"));
    return parseResponseData<PendingInviteForUser[]>(response);
  },
};

// ─── Billing types ────────────────────────────────────────────────────────────

export type BillingPlan = {
  key: string;
  name: string;
  monthly_base_usd_cents: number;
  queries_monthly_limit: number;
  is_paid: boolean;
};

export type BillingSubscription = {
  tenant_id: string;
  plan: string;
  status: string;
  provider_customer_id: string | null;
  provider_subscription_id: string | null;
  current_period_start: string | null;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
  // M5 / F8: drives the trial banner. ISO timestamp when the
  // current trial ends; null when not on trial.
  trial_until: string | null;
  // M5 / B11: ISO timestamp of the first failed charge. UI shows
  // a dunning banner when set.
  past_due_since: string | null;
};

export type BillingInvoice = {
  id: string;
  status: string;
  amount_usd_cents: number;
  paid_at: string | null;
  pdf_url: string | null;
};

export type BillingUsageDailyPoint = { date: string; queries: number };

export type BillingUsage = {
  window_days: number;
  daily: BillingUsageDailyPoint[];
  totals: { queries: number };
  plan: { key: string; name: string; queries_monthly_limit: number };
  current_period: {
    queries: number;
    limit: number;
    percent_used: number;
  };
};

export const billingApi = {
  plans: async (): Promise<BillingPlan[]> => {
    const response = await fetch(`${billingBase}/plans`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load plans"));
    return parseResponseData<BillingPlan[]>(response);
  },
  subscription: async (): Promise<BillingSubscription> => {
    const response = await authenticatedFetch(`${billingBase}/subscription`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load subscription"));
    return parseResponseData<BillingSubscription>(response);
  },
  checkout: async (plan: string, successUrl: string, cancelUrl: string): Promise<{ url: string; session_id: string }> => {
    const response = await authenticatedFetch(`${billingBase}/checkout`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ plan, success_url: successUrl, cancel_url: cancelUrl }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to create checkout session"));
    return parseResponseData<{ url: string; session_id: string }>(response);
  },
  invoices: async (): Promise<BillingInvoice[]> => {
    const response = await authenticatedFetch(`${billingBase}/invoices`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load invoices"));
    return parseResponseData<BillingInvoice[]>(response);
  },
  usage: async (windowDays = 30): Promise<BillingUsage> => {
    const response = await authenticatedFetch(
      `${billingBase}/usage?window_days=${windowDays}`,
      { cache: "no-store" },
    );
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load usage"));
    return parseResponseData<BillingUsage>(response);
  },
};

// ─── Embedding cost types ─────────────────────────────────────────────────────

export type EmbeddingCostTenant = {
  tenant_id: string;
  total_cost_usd: number;
  total_tokens: number;
  event_count: number;
};

export type EmbeddingCostSummary = {
  tenants: EmbeddingCostTenant[];
  total_cost_usd: number;
  window_days: number;
};

// ─── Account self-serve types ────────────────────────────────────────────────

export type AccountProfile = {
  id: string;
  email: string;
  full_name: string | null;
  username: string | null;
  role: string;
  email_verified: boolean;
  profile_image: string | null;
  pending_email: string | null;
  pending_deletion: { scheduled_for: string } | null;
};

export type AccountDeleteState = {
  scheduled_for: string | null;
  canceled: boolean;
  message: string;
};

export const accountApi = {
  me: async (): Promise<AccountProfile> => {
    const response = await authenticatedFetch(`${accountBase}/me`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load profile"));
    return parseResponseData<AccountProfile>(response);
  },

  updateProfile: async (body: { full_name?: string | null; profile_image?: string | null }): Promise<AccountProfile> => {
    const response = await authenticatedFetch(`${accountBase}/me`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to update profile"));
    return parseResponseData<AccountProfile>(response);
  },

  requestEmailChange: async (new_email: string, current_password: string): Promise<{ pending_email: string }> => {
    const response = await authenticatedFetch(`${accountBase}/email/change-request`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ new_email, current_password }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to request email change"));
    return parseResponseData<{ pending_email: string }>(response);
  },

  confirmEmailChange: async (token: string): Promise<{ email: string }> => {
    // Token comes from the emailed link; the caller may not be the same
    // browser/session that initiated the change. Intentionally NOT
    // authenticated — the token itself is the proof.
    const response = await fetch(`${accountBase}/email/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to confirm email"));
    return parseResponseData<{ email: string }>(response);
  },

  changePassword: async (current_password: string, new_password: string): Promise<{ sessions_revoked: boolean }> => {
    const response = await authenticatedFetch(`${accountBase}/password/change`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_password, new_password }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to change password"));
    return parseResponseData<{ sessions_revoked: boolean }>(response);
  },

  requestDelete: async (current_password: string): Promise<AccountDeleteState> => {
    const response = await authenticatedFetch(`${accountBase}/delete-request`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_password }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to schedule deletion"));
    return parseResponseData<AccountDeleteState>(response);
  },

  cancelDeleteByToken: async (token: string): Promise<AccountDeleteState> => {
    // Same rationale as confirmEmailChange — link-based, not session-based.
    const response = await fetch(`${accountBase}/delete-cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to cancel deletion"));
    return parseResponseData<AccountDeleteState>(response);
  },

  cancelDeleteSelf: async (): Promise<AccountDeleteState> => {
    const response = await authenticatedFetch(`${accountBase}/delete-cancel-self`, {
      method: "POST",
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to cancel deletion"));
    return parseResponseData<AccountDeleteState>(response);
  },
};

export const embeddingCostApi = {
  byTenant: async (windowDays = 30): Promise<EmbeddingCostSummary> => {
    const response = await authenticatedFetch(
      `${llmUsageBase}/embedding-cost?window_days=${windowDays}`,
      { cache: "no-store" },
    );
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load embedding costs"));
    return parseResponseData<EmbeddingCostSummary>(response);
  },
};

// ─── Roles & Permissions ──────────────────────────────────────────────────────

export interface PermissionItem {
  id: string;
  key: string;
  scope: "platform" | "org" | "workspace";
  description?: string | null;
}

export interface RoleItem {
  id: string;
  org_id: string | null;
  key: string;
  name: string;
  scope: "platform" | "org" | "workspace";
  is_system: boolean;
  description?: string | null;
  permission_keys: string[];
  created_at: string;
  updated_at: string;
}

export interface RoleCreatePayload {
  key: string;
  name: string;
  scope: "org" | "workspace";
  description?: string | null;
  permission_keys: string[];
}

export interface RoleUpdatePayload {
  name?: string;
  description?: string | null;
  permission_keys?: string[];
}

export const rolesApi = {
  listPermissions: async (): Promise<PermissionItem[]> => {
    const response = await authenticatedFetch(`${rolesBase}/permissions`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load permissions"));
    return parseResponseData<PermissionItem[]>(response);
  },

  list: async (orgId: string): Promise<RoleItem[]> => {
    const qs = new URLSearchParams({ org_id: orgId });
    const response = await authenticatedFetch(`${rolesBase}?${qs}`, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load roles"));
    return parseResponseData<RoleItem[]>(response);
  },

  create: async (orgId: string, body: RoleCreatePayload): Promise<RoleItem> => {
    const qs = new URLSearchParams({ org_id: orgId });
    const response = await authenticatedFetch(`${rolesBase}?${qs}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to create role"));
    return parseResponseData<RoleItem>(response);
  },

  update: async (roleId: string, body: RoleUpdatePayload): Promise<RoleItem> => {
    const response = await authenticatedFetch(`${rolesBase}/${roleId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to update role"));
    return parseResponseData<RoleItem>(response);
  },

  delete: async (roleId: string): Promise<void> => {
    const response = await authenticatedFetch(`${rolesBase}/${roleId}`, { method: "DELETE" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to delete role"));
  },
};


// ─── Plan catalog (org_admin) ────────────────────────────────────────────────

export interface PlanAdminItem {
  key: string;
  name: string;
  monthly_base_usd_cents: number;
  is_paid: boolean;
  is_system: boolean;
  paddle_price_id: string | null;
  paddle_price_env: string | null;
  queries_monthly_limit: number;
  request_rate_per_sec: number;
  max_upload_mb: number;
  documents_active_limit: number;
  seats: number;
  workspaces_limit: number;
  sort_order: number;
  created_at: string;
  updated_at: string;
}

export interface PlanCreatePayload {
  key: string;
  name: string;
  monthly_base_usd_cents?: number;
  is_paid?: boolean;
  paddle_price_id?: string | null;
  paddle_price_env?: string | null;
  queries_monthly_limit?: number;
  request_rate_per_sec?: number;
  max_upload_mb?: number;
  documents_active_limit?: number;
  seats?: number;
  workspaces_limit?: number;
  sort_order?: number;
}

export type PlanUpdatePayload = Partial<Omit<PlanCreatePayload, "key">>;

export const plansApi = {
  list: async (): Promise<PlanAdminItem[]> => {
    const response = await authenticatedFetch(plansBase, { cache: "no-store" });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to load plans"));
    return parseResponseData<PlanAdminItem[]>(response);
  },

  create: async (body: PlanCreatePayload): Promise<PlanAdminItem> => {
    const response = await authenticatedFetch(plansBase, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to create plan"));
    return parseResponseData<PlanAdminItem>(response);
  },

  update: async (planKey: string, body: PlanUpdatePayload): Promise<PlanAdminItem> => {
    const response = await authenticatedFetch(`${plansBase}/${encodeURIComponent(planKey)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to update plan"));
    return parseResponseData<PlanAdminItem>(response);
  },

  delete: async (planKey: string): Promise<void> => {
    const response = await authenticatedFetch(`${plansBase}/${encodeURIComponent(planKey)}`, {
      method: "DELETE",
    });
    if (!response.ok) throw new Error(await parseErrorMessage(response, "Failed to delete plan"));
  },
};
