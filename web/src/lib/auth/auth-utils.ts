import {
  type AuthProvider,
  type AuthCredentials,
  type AuthError,
  type User,
  type AuthStateChangeCallback,
  type AuthProviderOptions,
} from "./types";
import {
  login,
  logout,
  signup,
  getSession,
  refreshIfNeeded,
  getCurrentUser,
  onAuthStateChange,
  requestPasswordReset,
  updateUserProfile,
  updatePasswordWithCurrent,
} from "./authService";
import { getAuthApiBaseUrl } from "@/lib/utils";

// Thin wrapper around the project's own auth service. Despite the legacy
// "Supabase" name this codebase used to carry, none of the underlying
// transport is Supabase — it speaks to the FastAPI backend via
// `authService` (cookies + Bearer tokens). Renamed to `ApiAuthProvider`
// so the name no longer misleads new readers.
export class ApiAuthProvider implements AuthProvider {
  private options: AuthProviderOptions;

  constructor(options: AuthProviderOptions = {}) {
    this.options = {
      shouldPersistSession: true,
      redirectUrl:
        typeof window !== "undefined"
          ? `${window.location.origin}/api/auth/callback`
          : undefined,
      ...options,
    };
  }

  private formatError(error: AuthError | null): AuthError | null {
    if (!error) return null;
    return {
      message: error.message,
      status: error.status,
      code: error.code,
    };
  }

  async signUp(credentials: AuthCredentials) {
    const result = await signup(credentials);
    return {
      user: result.user,
      session: result.session,
      error: this.formatError(result.error),
    };
  }

  async signIn(credentials: AuthCredentials) {
    const result = await login(credentials);
    return {
      user: result.user,
      session: result.session,
      error: this.formatError(result.error),
    };
  }

  async signInWithGoogle() {
    if (typeof window !== "undefined") {
      const redirect = this.options.redirectUrl || window.location.origin;
      const url = new URL("google", `${getAuthApiBaseUrl()}/`);
      url.searchParams.set("redirect", redirect);
      window.location.href = url.toString();
    }

    return {
      user: null,
      session: null,
      error: null,
    };
  }

  async signOut() {
    const result = await logout();
    return { error: this.formatError(result.error) };
  }

  async getSession() {
    return getSession();
  }

  async refreshSession() {
    return refreshIfNeeded();
  }

  async getCurrentUser() {
    return getCurrentUser();
  }

  async updateUser(_attributes: Partial<User>) {
    return updateUserProfile(_attributes);
  }

  async resetPassword(_email: string) {
    return requestPasswordReset(_email);
  }

  async updatePassword(payload: { currentPassword: string; newPassword: string }) {
    return updatePasswordWithCurrent(payload);
  }

  onAuthStateChange(callback: AuthStateChangeCallback) {
    return onAuthStateChange(callback);
  }
}
