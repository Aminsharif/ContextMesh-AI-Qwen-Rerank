import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";
export const DEFAULT_API_URL = `${DEFAULT_API_BASE_URL}/api/v1`;

export function getApiUrl() {
  return process.env.NEXT_PUBLIC_API_URL || DEFAULT_API_URL;
}

export function getApiBaseUrl() {
  const configured =
    process.env.NEXT_PUBLIC_API_BASE_URL || process.env.NEXT_PUBLIC_API_URL;
  if (!configured) return DEFAULT_API_BASE_URL;
  const normalized = configured.replace(/\/+$/, "");
  return normalized.replace(/\/api\/v1$/, "");
}

export function getAuthApiBaseUrl() {
  return (
    process.env.NEXT_PUBLIC_AUTH_API_BASE_URL ||
    `${getApiBaseUrl()}/api/v1/auth`
  );
}
