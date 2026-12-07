import { NextResponse, type NextRequest } from "next/server";

const NO_AUTH_PATHS = ["/signin", "/login", "/signup", "/api/auth", "/sso"];

const PLATFORM_ADMIN_ROLES = new Set(["admin", "platform_admin"]);
const COMPLIANCE_ROLES = new Set(["compliance", "admin", "platform_admin"]);

function isTokenExpired(expiresAt: number | null, bufferSeconds = 30): boolean {
  if (!expiresAt) return true;
  const now = Math.floor(Date.now() / 1000);
  return expiresAt <= now + bufferSeconds;
}

export async function updateSession(request: NextRequest) {
  const { nextUrl, cookies } = request;
  const pathname = nextUrl.pathname;

  if (
    pathname.startsWith("/_next") ||
    pathname.startsWith("/favicon") ||
    pathname.startsWith("/public")
  ) {
    return NextResponse.next();
  }

  const isApiRequest = pathname.startsWith("/api/");
  // Legacy /admin route kept for backwards compat; new admin UI lives under /admin too
  const isAdminRoute = pathname.startsWith("/admin");
  // Compliance reviewer-only section
  const isComplianceRoute = pathname.startsWith("/compliance");
  const isAuthPath = NO_AUTH_PATHS.some((path) => pathname.startsWith(path));

  const accessToken = cookies.get("access_token")?.value || null;
  const refreshToken =
    cookies.get("refresh_access_token")?.value ||
    cookies.get("refresh_token")?.value ||
    null;
  const expiresAtRaw = cookies.get("expires_at")?.value || null;
  const expiresAt = expiresAtRaw ? Number(expiresAtRaw) : null;

  let hasValidToken = !!accessToken && !isTokenExpired(expiresAt);
  const role = cookies.get("user_role")?.value || null;

  const response = NextResponse.next();

  if (!hasValidToken && refreshToken) {
    const baseUrl =
      process.env.NEXT_PUBLIC_AUTH_API_BASE_URL ||
      "http://localhost:8000/api/v1/auth";

    try {
      const refreshResponse = await fetch(`${baseUrl}/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });

      if (refreshResponse.ok) {
        const data = (await refreshResponse.json()) as {
          access_token: string;
          expires_at: number;
        };

        const maxAge = Math.max(
          0,
          data.expires_at - Math.floor(Date.now() / 1000),
        );

        response.cookies.set("access_token", data.access_token, {
          path: "/",
          maxAge,
          sameSite: "lax",
          secure: nextUrl.protocol === "https:",
        });
        response.cookies.set("expires_at", String(data.expires_at), {
          path: "/",
          maxAge,
          sameSite: "lax",
          secure: nextUrl.protocol === "https:",
        });

        hasValidToken = true;
      } else {
        response.cookies.delete("access_token");
        response.cookies.delete("refresh_access_token");
        response.cookies.delete("expires_at");
        hasValidToken = false;
      }
    } catch {
      response.cookies.delete("access_token");
      response.cookies.delete("refresh_access_token");
      response.cookies.delete("expires_at");
      hasValidToken = false;
    }
  }

  if (!hasValidToken && !refreshToken && !isAuthPath) {
    if (isApiRequest) {
      return NextResponse.json(
        { error: "Unauthorized", message: "Authentication required" },
        { status: 401 },
      );
    }
    const url = nextUrl.clone();
    url.pathname = "/login";
    return NextResponse.redirect(url);
  }

  if (hasValidToken && isAuthPath) {
    const url = nextUrl.clone();
    url.pathname = "/workspaces";
    return NextResponse.redirect(url);
  }

  // Legacy /admin: allow "admin" and "platform_admin"
  if (hasValidToken && isAdminRoute && !PLATFORM_ADMIN_ROLES.has(role ?? "")) {
    const url = nextUrl.clone();
    url.pathname = "/workspaces";
    return NextResponse.redirect(url);
  }

  // Compliance section: compliance reviewers + admins
  if (hasValidToken && isComplianceRoute && !COMPLIANCE_ROLES.has(role ?? "")) {
    const url = nextUrl.clone();
    url.pathname = "/workspaces";
    return NextResponse.redirect(url);
  }

  return response;
}
