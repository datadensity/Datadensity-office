/**
 * Name of the HTTP-only session cookie set by the backend
 * (backend setting SESSION_COOKIE_NAME). The frontend never reads its value;
 * proxy.ts only checks that it exists to avoid flashing protected pages.
 */
export const SESSION_COOKIE = "lp_session";
