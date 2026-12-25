import { NextResponse, type NextRequest } from "next/server";
import { SESSION_COOKIE } from "@/lib/session";

/**
 * Optimistic gate: no session cookie means not signed in, so skip rendering
 * the app and go straight to /login. Whether the cookie is *valid* is decided
 * by the backend (SessionProvider handles a 401).
 */
export function proxy(request: NextRequest) {
  if (request.cookies.has(SESSION_COOKIE)) return NextResponse.next();

  const login = new URL("/login", request.url);
  login.searchParams.set("next", request.nextUrl.pathname);
  return NextResponse.redirect(login);
}

export const config = {
  matcher: [
    "/dashboard/:path*",
    "/copilot/:path*",
    "/inbox/:path*",
    "/documents/:path*",
    "/invoices/:path*",
    "/expenses/:path*",
    "/banking/:path*",
    "/people/:path*",
    "/reimbursements/:path*",
    "/payroll/:path*",
    "/approvals/:path*",
    "/contacts/:path*",
    "/integrations/:path*",
    "/settings/:path*",
    "/onboarding/:path*",
  ],
};
