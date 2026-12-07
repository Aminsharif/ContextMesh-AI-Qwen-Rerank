import { Deployment } from "@/app/types/deployment";
import { authenticatedFetch } from "@/lib/auth/authService";

/**
 * Get deployments for local development
 */
export function getLocalDeployments(): Deployment[] {
  const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

  return [
    {
      id: "knowledege",
      deploymentUrl: apiUrl,
      tenantId: "local",
      name: "Agent",
    },
  ];
}

/**
 * Fetch deployments - for LangGraph Cloud (not used in local dev)
 */
export async function fetchDeployments(): Promise<Deployment[]> {
  const res = await authenticatedFetch("/api/deployments", {});
  if (!res.ok) throw new Error("Failed to fetch deployments");
  return res.json();
}

/**
 * Get deployments based on environment
 */
export function getDeployments(): Deployment[] {
  // For local development, use static config
  // For production, you'd use fetchDeployments() instead
  const isLocal =
    process.env.NODE_ENV === "development" ||
    process.env.NEXT_PUBLIC_API_URL?.includes("localhost");

  if (isLocal) {
    return getLocalDeployments();
  }

  // For production, you'd need to handle async fetchDeployments differently
  throw new Error("Production deployments fetching not implemented yet");
}
