// Platform-level roles. Workspace-scoped roles live in WorkspaceMember.role.
export type PlatformRole = "admin" | "platform_admin" | "workspace_admin" | "member" | "compliance";

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  description?: string | null;
  logo_url?: string | null;
  default_system_prompt?: string | null;
  default_model?: string | null;
  is_active: boolean;
  created_by?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  /** Role the current user holds in this workspace */
  role: string;
}

export interface WorkspaceMember {
  id: string;
  workspace_id: string;
  user_id: string;
  role: string;
  invited_by?: string | null;
  created_at?: string | null;
}

export interface User {
  id: string;
  email: string | null;
  role?: PlatformRole | string | null;
  roles?: Array<{
    id: string;
    name: string;
  }> | null;
  displayName?: string | null;
  username?: string | null;
  firstName?: string | null;
  lastName?: string | null;
  companyName?: string | null;
  avatarUrl?: string | null;
  metadata?: Record<string, any>;
}

export interface Session {
  user: User | null;
  accessToken: string | null;
  refreshToken?: string | null;
  expiresAt?: number;
}

export interface AuthError {
  message: string;
  status?: number;
  code?: string;
}

export interface AuthProviderOptions {
  redirectUrl?: string;
  shouldPersistSession?: boolean;
}

export interface AuthCredentials {
  email: string;
  password: string;
  metadata?: Record<string, any>;
}

export interface AuthStateChangeCallback {
  (session: Session | null): void;
}

export interface AuthProvider {
  // Core authentication methods
  signUp: (credentials: AuthCredentials) => Promise<{
    user: User | null;
    session: Session | null;
    error: AuthError | null;
  }>;

  signIn: (credentials: AuthCredentials) => Promise<{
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

  // Session management
  getSession: () => Promise<Session | null>;
  refreshSession: () => Promise<Session | null>;

  // User operations
  getCurrentUser: () => Promise<User | null>;
  updateUser: (attributes: Partial<User>) => Promise<{
    user: User | null;
    error: AuthError | null;
  }>;

  // Password management
  resetPassword: (email: string) => Promise<{ error: AuthError | null }>;
  updatePassword: (payload: {
    currentPassword: string;
    newPassword: string;
  }) => Promise<{ error: AuthError | null }>;

  // Event listeners
  onAuthStateChange: (callback: AuthStateChangeCallback) => {
    unsubscribe: () => void;
  };
}
