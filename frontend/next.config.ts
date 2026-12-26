import type { NextConfig } from "next";

const dev = process.env.NODE_ENV !== "production";
// The API serves data and document files; nothing else is loaded from elsewhere.
// A relative NEXT_PUBLIC_API_URL ("/api/v1") means this app forwards to the API
// (src/app/api/v1/[...path]/route.ts, D-041), so the API is the app's own origin.
const apiSetting = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";
const api = apiSetting.startsWith("/") ? "" : new URL(apiSetting).origin;

// Scripts need 'unsafe-inline' for Next's inline bootstrap: nonces would make
// every page dynamic (no prerendering). React escapes all output and the app
// never injects HTML, which is the XSS defence that matters (docs/security.md).
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  `img-src 'self' data: blob: ${api}`,
  "font-src 'self'",
  `connect-src 'self' ${api}${dev ? " ws: wss:" : ""}`,
  `frame-src 'self' ${api}`, // receipts and bills (PDF) are shown in an iframe
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: contentSecurityPolicy },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  // The microphone is allowed for this site only: copilot voice input (browser speech
  // recognition, D-046).
  { key: "Permissions-Policy", value: "camera=(), microphone=(self), geolocation=()" },
  ...(dev
    ? []
    : [{ key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" }]),
];

const nextConfig: NextConfig = {
  // Self-contained server bundle for small Docker images (see frontend/Dockerfile).
  output: "standalone",
  // The browser tests build into their own folder so they never replace this build (D-054).
  distDir: process.env.NEXT_DIST_DIR || ".next",
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  async headers() {
    // Not on forwarded API responses: the API sets its own (a document file may be framed).
    return [{ source: "/((?!api/).*)", headers: securityHeaders }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
