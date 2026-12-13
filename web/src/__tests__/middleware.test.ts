// @vitest-environment node
import crypto from "node:crypto";
import zlib from "node:zlib";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  enforceStaffRoute,
  evaluateStaffRouteAccess,
  resolveStaffSession,
  verifySignedSessionCookieNode,
} from "@/lib/serverAuth";

const mockCookieGet = vi.fn();
const mockHeadersGet = vi.fn();
const mockRedirect = vi.fn((url: string) => {
  throw new Error(`NEXT_REDIRECT:${url}`);
});

vi.mock("next/headers", () => ({
  cookies: vi.fn(async () => ({ get: mockCookieGet })),
  headers: vi.fn(async () => ({ get: mockHeadersGet })),
}));

vi.mock("next/navigation", () => ({
  redirect: (url: string) => mockRedirect(url),
}));

function toBase64Url(buf: Buffer): string {
  return buf.toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function signItsDangerousSession(
  payload: Record<string, string>,
  secret: string,
  tsOffsetSec = 0,
  compress = false,
): string {
  const rawJson = Buffer.from(JSON.stringify(payload), "utf8");
  const payloadB64 = compress
    ? `.${toBase64Url(zlib.deflateSync(rawJson))}`
    : toBase64Url(rawJson);
  const tsSec = Math.floor(Date.now() / 1000) + tsOffsetSec;
  const tsBuf = Buffer.alloc(6);
  tsBuf.writeUIntBE(tsSec, 0, 6);
  let firstNonZero = 0;
  while (firstNonZero < tsBuf.length - 1 && tsBuf[firstNonZero] === 0) {
    firstNonZero += 1;
  }
  const tsB64 = toBase64Url(tsBuf.subarray(firstNonZero));
  const signedInput = `${payloadB64}.${tsB64}`;
  const key = crypto.createHash("sha1").update(`saarthi-console-authsigner${secret}`).digest();
  const sig = toBase64Url(crypto.createHmac("sha1", key).update(signedInput).digest());
  return `${signedInput}.${sig}`;
}

function makeHeaders(map: Record<string, string>) {
  return {
    get: (name: string) => map[name.toLowerCase()] ?? map[name] ?? null,
  };
}

describe("Node.js server authentication and RBAC guard (Vercel Services compatible)", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("allows /?sample=1 in non-production development mode without cookie", () => {
    const decision = evaluateStaffRouteAccess({
      pathname: "/",
      search: "?sample=1",
      session: { authenticated: false, reason: "missing" },
      headersLike: makeHeaders({ host: "localhost:3000" }),
      isProduction: false,
    });
    expect(decision.action).toBe("allow");
  });

  it("blocks /?sample=1 in production mode when unauthenticated (never allow bypass in prod)", () => {
    const decision = evaluateStaffRouteAccess({
      pathname: "/",
      search: "?sample=1",
      session: { authenticated: false, reason: "missing" },
      headersLike: makeHeaders({ host: "saarthi-demo.vercel.app", "x-forwarded-proto": "https" }),
      isProduction: true,
    });
    expect(decision.action).toBe("redirect");
    if (decision.action === "redirect") {
      expect(decision.target).toBe("/login?next=%2F%3Fsample%3D1");
    }
  });

  it("redirects unauthenticated LIVE /, /reception, /nurse, and /audit to /login", () => {
    for (const path of ["/", "/reception", "/nurse", "/audit"]) {
      const decision = evaluateStaffRouteAccess({
        pathname: path,
        session: { authenticated: false, reason: "missing" },
        headersLike: makeHeaders({ host: "127.0.0.1:3001" }),
        isProduction: false,
      });
      expect(decision.action).toBe("redirect");
      if (decision.action === "redirect") {
        expect(decision.target).toContain("/login?next=");
        expect(decision.absoluteTarget).toMatch(/^http:\/\/127\.0\.0\.1:3001\/login/);
      }
    }
  });

  it("verifies both uncompressed and legacy compressed itsdangerous cookies in Node.js without backend fetch", async () => {
    vi.stubEnv("SESSION_SECRET", "unit-test-session-secret");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const uncompressedTok = signItsDangerousSession(
      { sub: "supervisor", role: "supervisor" },
      "unit-test-session-secret",
      0,
      false,
    );
    const supSession = await resolveStaffSession({
      headersLike: makeHeaders({ host: "saarthi-demo.vercel.app" }),
      cookieValue: uncompressedTok,
    });
    expect(supSession).toEqual({
      authenticated: true,
      user: { username: "supervisor", role: "supervisor" },
    });

    const legacyCompressedTok = signItsDangerousSession(
      { sub: "nurse", role: "nurse" },
      "unit-test-session-secret",
      0,
      true,
    );
    const nurseSession = await resolveStaffSession({
      headersLike: makeHeaders({ host: "saarthi-demo.vercel.app" }),
      cookieValue: legacyCompressedTok,
    });
    expect(nurseSession).toEqual({
      authenticated: true,
      user: { username: "nurse", role: "nurse" },
    });

    const expiredTok = signItsDangerousSession(
      { sub: "supervisor", role: "supervisor" },
      "unit-test-session-secret",
      -(9 * 3600),
      false,
    );
    const expiredSession = await resolveStaffSession({
      headersLike: makeHeaders({ host: "saarthi-demo.vercel.app" }),
      cookieValue: expiredTok,
    });
    expect(expiredSession).toEqual({ authenticated: false, reason: "expired" });

    expect(verifySignedSessionCookieNode("tampered.token.sig", "unit-test-session-secret")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("falls back to BACKEND_INTERNAL_URL or same-origin host auth check when SESSION_SECRET is unset", async () => {
    vi.stubEnv("SESSION_SECRET", "");
    vi.stubEnv("BACKEND_INTERNAL_URL", "");
    const fetchMock = vi.fn().mockImplementation(async (url, init?: RequestInit) => {
      expect(String(url)).toBe("http://127.0.0.1:3001/api/v1/auth/me");
      const cookie = String((init?.headers as Record<string, string>)?.cookie || "");
      const role = cookie.includes("rec") ? "receptionist" : "nurse";
      return new Response(JSON.stringify({ username: role, role }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const nurseSession = await resolveStaffSession({
      headersLike: makeHeaders({ host: "127.0.0.1:3001" }),
      cookieValue: "nurse-tok",
      fetchFn: fetchMock,
    });
    const nurseOnReception = evaluateStaffRouteAccess({
      pathname: "/reception",
      session: nurseSession,
      headersLike: makeHeaders({ host: "127.0.0.1:3001" }),
      isProduction: false,
    });
    expect(nurseOnReception).toEqual({
      action: "redirect",
      target: "/nurse",
      absoluteTarget: "http://127.0.0.1:3001/nurse",
    });

    const recSession = await resolveStaffSession({
      headersLike: makeHeaders({ host: "127.0.0.1:3001" }),
      cookieValue: "rec-tok",
      fetchFn: fetchMock,
    });
    const recOnNurse = evaluateStaffRouteAccess({
      pathname: "/nurse",
      session: recSession,
      headersLike: makeHeaders({ host: "127.0.0.1:3001" }),
      isProduction: false,
    });
    expect(recOnNurse).toEqual({
      action: "redirect",
      target: "/reception",
      absoluteTarget: "http://127.0.0.1:3001/reception",
    });

    const nurseOnAudit = evaluateStaffRouteAccess({
      pathname: "/audit",
      session: nurseSession,
      headersLike: makeHeaders({ host: "127.0.0.1:3001" }),
      isProduction: false,
    });
    expect(nurseOnAudit.action).toBe("allow");
  });

  it("enforces Server Component redirects via enforceStaffRoute without Edge runtime", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("SESSION_SECRET", "unit-test-session-secret");

    mockHeadersGet.mockImplementation((k: string) =>
      k.toLowerCase() === "host" ? "saarthi-demo.vercel.app" : null,
    );
    mockCookieGet.mockReturnValue(undefined);

    await expect(enforceStaffRoute({ pathname: "/reception" })).rejects.toThrow(
      "NEXT_REDIRECT:/login?next=%2Freception",
    );

    const recToken = signItsDangerousSession(
      { sub: "receptionist", role: "receptionist" },
      "unit-test-session-secret",
    );
    mockCookieGet.mockReturnValue({ value: recToken });

    await expect(enforceStaffRoute({ pathname: "/nurse" })).rejects.toThrow("NEXT_REDIRECT:/reception");

    const user = await enforceStaffRoute({ pathname: "/reception" });
    expect(user).toEqual({ username: "receptionist", role: "receptionist" });
  });

  it("allows patient /call route without authentication", () => {
    const decision = evaluateStaffRouteAccess({
      pathname: "/call",
      session: { authenticated: false, reason: "missing" },
      headersLike: makeHeaders({ host: "saarthi-demo.vercel.app" }),
      isProduction: true,
    });
    expect(decision.action).toBe("allow");
  });
});
