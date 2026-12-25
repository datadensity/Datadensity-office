/**
 * Forwards /api/v1/* to the Datadensity office API (D-041).
 *
 * On Render without a domain, the frontend and the API get two *.onrender.com
 * addresses, which browsers treat as different sites: the session cookie would
 * never be shared. So the browser talks only to this app, and this route passes
 * each request to the API over Render's private network. Redirects (Google
 * sign-in), Set-Cookie headers and upload bodies pass through unchanged.
 *
 * Target: API_INTERNAL_URL, or http://API_INTERNAL_HOSTPORT (render.yaml), or
 * the local API. Not used when NEXT_PUBLIC_API_URL points straight at an API.
 */
import type { NextRequest } from "next/server";

// Connection-level headers belong to one hop, not to the forwarded request.
const HOP_BY_HOP = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "host",
  "expect", // `Expect: 100-continue` (large uploads); Node's fetch refuses it
  "content-length",
  "content-encoding", // fetch has already decoded the body
]);

function apiOrigin(): string {
  const url = process.env.API_INTERNAL_URL;
  if (url) return url.replace(/\/$/, "");
  const hostport = process.env.API_INTERNAL_HOSTPORT;
  return hostport ? `http://${hostport}` : "http://localhost:8000";
}

async function forward(request: NextRequest): Promise<Response> {
  const target = `${apiOrigin()}${request.nextUrl.pathname}${request.nextUrl.search}`;

  const headers = new Headers();
  request.headers.forEach((value, key) => {
    if (!HOP_BY_HOP.has(key)) headers.set(key, value);
  });
  headers.set("x-forwarded-proto", request.headers.get("x-forwarded-proto") ?? "https");
  headers.set("x-forwarded-host", request.headers.get("host") ?? request.nextUrl.host);

  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body: hasBody ? request.body : undefined,
      // Streams uploads instead of buffering them (required by Node for a stream body).
      ...(hasBody ? { duplex: "half" } : {}),
      redirect: "manual",
      cache: "no-store",
    } as RequestInit);
  } catch (error) {
    const cause = (error as { cause?: { code?: string; message?: string } }).cause;
    console.error(
      "api forward failed",
      request.method,
      request.nextUrl.pathname,
      cause?.code ?? cause?.message ?? String(error),
    );
    // The API refuses an oversized body before reading it (413) and closes the
    // connection, which fails the forwarded upload mid-stream. Say so plainly.
    const length = Number(request.headers.get("content-length") ?? 0);
    const tooLarge = hasBody && length > 1024 * 1024;
    return Response.json(
      {
        error: tooLarge
          ? {
              code: "payload_too_large",
              message: "The file or request is too large.",
              details: {},
              request_id: null,
            }
          : {
              code: "external_service_error",
              message: "Datadensity office is starting or unreachable. Try again in a minute.",
              details: {},
              request_id: null,
            },
      },
      { status: tooLarge ? 413 : 502 },
    );
  }

  const out = new Headers();
  upstream.headers.forEach((value, key) => {
    if (!HOP_BY_HOP.has(key) && key !== "set-cookie") out.set(key, value);
  });
  for (const cookie of upstream.headers.getSetCookie()) out.append("set-cookie", cookie);
  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: out,
  });
}

export const GET = forward;
export const HEAD = forward;
export const POST = forward;
export const PUT = forward;
export const PATCH = forward;
export const DELETE = forward;
