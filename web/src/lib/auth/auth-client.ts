"use client";

import { useAuthContext } from "@/providers/Auth";

type User = {
  id: string;
  email: string;
} | null;

export function useUser(): { user: User; loading: boolean } {
  const { user, isLoading, isAuthenticated } = useAuthContext();

  const mappedUser: User =
    isAuthenticated && user?.id && user.email
      ? {
          id: user.id,
          email: user.email,
        }
      : null;

  return {
    user: mappedUser,
    loading: isLoading,
  };
}
