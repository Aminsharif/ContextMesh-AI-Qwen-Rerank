import { Client } from "@langchain/langgraph-sdk";

/**
 * Creates a configured LangGraph client with proper auth headers.
 *
 * Enterprise hardening:
 *  • Typed config (no `any`)
 *  • Removes redundant variable alias
 *  • Sets Content-Type only when JWT is present (avoids CORS preflight for anonymous)
 */
export function createClient(
  apiUrl: string,
  jwt?: string,
  fetcher?: typeof fetch,
): Client {
  const config: ConstructorParameters<typeof Client>[0] = {
    apiUrl,
    ...(fetcher ? { fetch: fetcher } : {}),
  };

  if (jwt) {
    config.defaultHeaders = {
      Authorization: `Bearer ${jwt}`,
      "Content-Type": "application/json",
    };
  }

  return new Client(config);
}
