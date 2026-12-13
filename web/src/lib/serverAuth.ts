import crypto from "node:crypto";
import zlib from "node:zlib";
import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import type { StaffSessionInfo } from "@/components/console/StaffNavBar";

export const SESSION_COOKIE_NAME = "saarthi_session";
const SESSION_SALT = "saarthi-console-auth";
const SESSION_MAX_AGE_SEC = 8 * 3600;
const PROTECTED_PREFIXES = ["/", "/reception", "/nurse", "/audit"];

export interface HeaderLookup {
  get(name: string): string | null;
}

export type SessionLookupResult =
  | { authenticated: true; user: StaffSessionInfo }
  | { authenticated: false; reason: "missing" | "expired" };

export type RouteAccessDecision =
  | { action: "allow"; user: StaffSessionInfo | null }
  | { action: "redirect"; target: string; absoluteTarget: string };

export function verifySignedSessionCookieNode(
  token: string,
  secret: string,
  nowSec: number = Math.floor(Date.now() / 1000),
): StaffSessionInfo | null {
  const lastDot = token.lastIndexOf(".");
  if (lastDot <= 0) return null;
  const secondLastDot = token.lastIndexOf(".", lastDot - 1);
  if (secondLastDot <= 0) return null;

  const payloadPart = token.slice(0, secondLastDot);
  const tsPart = token.slice(secondLastDot + 1, lastDot);
  const sigPart = token.slice(lastDot + 1);
  const signedInput = token.slice(0, lastDot);

  try {
    const key = crypto.createHash("sha1").update(`${SESSION_SALT}signer${secret}`, "utf8").digest();
    const expectedSig = crypto.createHmac("sha1", key).update(signedInput, "utf8").digest();
    const sigBytes = Buffer.from(sigPart, "base64url");
    if (sigBytes.length !== expectedSig.length || !crypto.timingSafeEqual(expectedSig, sigBytes)) {
      return null;
    }

    const tsBytes = Buffer.from(tsPart, "base64url");
    if (tsBytes.length === 0) return null;
    let issuedAtSec = 0;
    for (const b of tsBytes) {
      issuedAtSec = issuedAtSec * 256 + b;
    }
    if (nowSec - issuedAtSec > SESSION_MAX_AGE_SEC || issuedAtSec > nowSec + 60) {
      return null;
    }

    const compressed = payloadPart.startsWith(".");
    const encodedBytes = Buffer.from(compressed ? payloadPart.slice(1) : payloadPart, "base64url");
    const jsonBytes = compressed ? zlib.inflateSync(encodedBytes) : encodedBytes;
    const claims = JSON.parse(jsonBytes.toString("utf8")) as { sub?: unknown; role?: unknown };
    if (typeof claims.sub !== "string" || !claims.sub.trim()) {
      return null;
    }
    return {
      username: claims.sub.trim(),
      role: typeof claims.role === "string" && claims.role.trim() ? claims.role.trim() : "supervisor",
    };
  } catch {
    return null;
  }
}

export function resolveRequestOriginFromHeaders(headersLike: HeaderLookup): string {
  const hostHeader = headersLike.get("host");
  const forwardedHost = headersLike.get("x-forwarded-host");
  const chosenHost = (hostHeader || forwardedHost || "127.0.0.1:3001").split(",")[0].trim();
  const forwardedProto = headersLike.get("x-forwarded-proto");
  const firstForwardedProto = forwardedProto?.split(",")[0]?.trim();
  const proto = firstForwardedProto
    ? `${firstForwardedProto.replace(/:$/, "")}:`
    : "http:";
  return `${proto}//${chosenHost}`;
}

export function buildRelativeRedirectPath(
  pathname: string,
  params?: Record<string, string>,
): string {
  if (!params || Object.keys(params).length === 0) {
    return pathname;
  }
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    sp.set(k, v);
  }
  return `${pathname}?${sp.toString()}`;
}

export async function resolveStaffSession({
  headersLike,
  cookieValue,
  fetchFn = fetch,
}: {
  headersLike: HeaderLookup;
  cookieValue?: string | null;
  fetchFn?: typeof fetch;
}): Promise<SessionLookupResult> {
  if (!cookieValue) {
    return { authenticated: false, reason: "missing" };
  }

  const sessionSecret = process.env.SESSION_SECRET?.trim();
  if (sessionSecret) {
    const user = verifySignedSessionCookieNode(cookieValue, sessionSecret);
    if (user) {
      return { authenticated: true, user };
    }
    return { authenticated: false, reason: "expired" };
  }

  const internalBackend = process.env.BACKEND_INTERNAL_URL?.trim()?.replace(/\/+$/, "");
  const authBaseUrl = internalBackend || resolveRequestOriginFromHeaders(headersLike);
  try {
    const authRes = await fetchFn(`${authBaseUrl}/api/v1/auth/me`, {
      headers: { cookie: `${SESSION_COOKIE_NAME}=${cookieValue}` },
      cache: "no-store",
    });
    if (authRes.ok) {
      const me = (await authRes.json().catch(() => ({}))) as {
        username?: string;
        role?: string;
        redirect_to?: string;
        permissions?: string[];
      };
      return {
        authenticated: true,
        user: {
          username: String(me.username || "staff"),
          role: String(me.role || "supervisor"),
          redirect_to: me.redirect_to,
          permissions: me.permissions,
        },
      };
    }
  } catch {
    // Backend unavailable -> fail closed
  }
  return { authenticated: false, reason: "expired" };
}

export function evaluateStaffRouteAccess({
  pathname,
  search = "",
  session,
  headersLike,
  isProduction = process.env.NODE_ENV === "production" || process.env.VERCEL_ENV === "production",
}: {
  pathname: string;
  search?: string;
  session: SessionLookupResult;
  headersLike: HeaderLookup;
  isProduction?: boolean;
}): RouteAccessDecision {
  if (
    pathname.startsWith("/_next") ||
    pathname.startsWith("/api") ||
    pathname.startsWith("/login") ||
    pathname.startsWith("/call") ||
    pathname === "/favicon.ico"
  ) {
    return { action: "allow", user: null };
  }

  const requiresAuth =
    pathname === "/" || PROTECTED_PREFIXES.some((p) => p !== "/" && pathname.startsWith(p));
  if (!requiresAuth) {
    return { action: "allow", user: null };
  }

  const normalizedSearch = search && !search.startsWith("?") ? `?${search}` : search;
  const searchParams = new URLSearchParams(normalizedSearch.replace(/^\?/, ""));

  // Dev-only static SAMPLE preview bypass (NEVER permitted in production)
  if (!isProduction && pathname === "/" && searchParams.get("sample") === "1") {
    return { action: "allow", user: null };
  }

  const origin = resolveRequestOriginFromHeaders(headersLike);
  const fullPath = `${pathname}${normalizedSearch}`;

  if (!session.authenticated) {
    const params: Record<string, string> = { next: fullPath };
    if (session.reason === "expired") {
      params.reason = "expired";
    }
    const target = buildRelativeRedirectPath("/login", params);
    return {
      action: "redirect",
      target,
      absoluteTarget: `${origin}${target}`,
    };
  }

  const role = session.user.role || "supervisor";
  const isNurse = role === "nurse" || role === "triage_nurse";
  if (pathname === "/" && role !== "supervisor") {
    const target = role === "receptionist" ? "/reception" : "/nurse";
    return { action: "redirect", target, absoluteTarget: `${origin}${target}` };
  }
  if (pathname.startsWith("/reception") && role !== "supervisor" && role !== "receptionist") {
    return { action: "redirect", target: "/nurse", absoluteTarget: `${origin}/nurse` };
  }
  if (pathname.startsWith("/nurse") && role !== "supervisor" && !isNurse) {
    return { action: "redirect", target: "/reception", absoluteTarget: `${origin}/reception` };
  }

  return { action: "allow", user: session.user };
}

export async function enforceStaffRoute({
  pathname,
  search = "",
}: {
  pathname: string;
  search?: string;
}): Promise<StaffSessionInfo | null> {
  const normalizedSearch = search && !search.startsWith("?") ? `?${search}` : search;
  const searchParams = new URLSearchParams(normalizedSearch.replace(/^\?/, ""));
  const isProduction = process.env.NODE_ENV === "production" || process.env.VERCEL_ENV === "production";

  if (!isProduction && pathname === "/" && searchParams.get("sample") === "1") {
    return null;
  }

  const [cookieStore, headersList] = await Promise.all([cookies(), headers()]);
  const sessionCookie = cookieStore.get(SESSION_COOKIE_NAME)?.value;
  const session = await resolveStaffSession({
    headersLike: headersList,
    cookieValue: sessionCookie,
  });
  const decision = evaluateStaffRouteAccess({
    pathname,
    search: normalizedSearch,
    session,
    headersLike: headersList,
    isProduction,
  });

  if (decision.action === "redirect") {
    redirect(decision.target);
  }
  return decision.user;
}
