// @vitest-environment node
import crypto from "node:crypto";
import zlib from "node:zlib";
import { describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { middleware } from "@/middleware";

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
  // Trim leading zero bytes to match itsdangerous compact big-endian encoding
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

describe("Authentication middleware policy", () => {
  it("allows /?sample=1 in non-production development mode without cookie", async () => {
    vi.stubEnv("NODE_ENV", "development");
    const req = new NextRequest("http://localhost:3000/?sample=1");
    const res = await middleware(req);
    expect(res.status).toBe(200);
    expect(res.headers.get("location")).toBeNull();
    vi.unstubAllEnvs();
  });

  it("blocks /?sample=1 in production mode when unauthenticated (never allow bypass in prod)", async () => {
    vi.stubEnv("NODE_ENV", "production");
    const req = new NextRequest("http://localhost:3000/?sample=1");
    const res = await middleware(req);
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toContain("/login");
    vi.unstubAllEnvs();
  });

  it("redirects unauthenticated LIVE /, /reception, /nurse, and /audit to /login", async () => {
    vi.stubEnv("NODE_ENV", "development");
    for (const path of ["/", "/reception", "/nurse", "/audit"]) {
      const req = new NextRequest(`http://localhost:3000${path}`);
      const res = await middleware(req);
      expect(res.status).toBe(307);
      expect(res.headers.get("location")).toContain("/login");
    }
    vi.unstubAllEnvs();
  });

  it("enforces RBAC route redirects for authenticated receptionist and nurse roles via same-origin auth fallback", async () => {
    vi.stubEnv("NODE_ENV", "development");

    const fetchMock = vi.fn().mockImplementation(async (url, init?: RequestInit) => {
      expect(String(url)).toMatch(/^http:\/\/(localhost:3000|127\.0\.0\.1:3001)\/api\/v1\/auth\/me$/);
      const cookie = String((init?.headers as Record<string, string>)?.cookie || "");
      const role = cookie.includes("rec") ? "receptionist" : "nurse";
      return new Response(JSON.stringify({ username: role, role }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const recOnNurse = await middleware(
      new NextRequest("http://localhost:3000/nurse", { headers: { cookie: "saarthi_session=rec" } }),
    );
    expect(recOnNurse.status).toBe(307);
    expect(recOnNurse.headers.get("location")).toContain("/reception");

    const nurseOnReception = await middleware(
      new NextRequest("http://localhost:3000/reception", { headers: { cookie: "saarthi_session=nurse" } }),
    );
    expect(nurseOnReception.status).toBe(307);
    expect(nurseOnReception.headers.get("location")).toContain("/nurse");

    const nurseOnAudit = await middleware(
      new NextRequest("http://localhost:3000/audit", { headers: { cookie: "saarthi_session=nurse" } }),
    );
    expect(nurseOnAudit.status).toBe(200);

    // Must preserve 127.0.0.1 host instead of rewriting to localhost
    const nurseOn127 = await middleware(
      new NextRequest("http://127.0.0.1:3001/reception", {
        headers: { cookie: "saarthi_session=nurse", host: "127.0.0.1:3001" },
      }),
    );
    expect(nurseOn127.status).toBe(307);
    expect(nurseOn127.headers.get("location")).toBe("http://127.0.0.1:3001/nurse");
    expect(nurseOn127.headers.get("location")).not.toContain("localhost");

    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("verifies signed session cookies directly in Edge middleware without network fetch when SESSION_SECRET is set", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("SESSION_SECRET", "unit-test-session-secret");

    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const validSupToken = signItsDangerousSession(
      { sub: "supervisor", role: "supervisor" },
      "unit-test-session-secret",
      0,
      false,
    );
    const okRes = await middleware(
      new NextRequest("https://saarthi-demo.vercel.app/", {
        headers: { cookie: `saarthi_session=${validSupToken}`, host: "saarthi-demo.vercel.app" },
      }),
    );
    expect(okRes.status).toBe(200);
    expect(fetchMock).not.toHaveBeenCalled();

    const compressedNurseToken = signItsDangerousSession(
      { sub: "nurse", role: "nurse" },
      "unit-test-session-secret",
      0,
      true,
    );
    const fallbackFetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ username: "nurse", role: "nurse" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fallbackFetchMock);
    const compressedOk = await middleware(
      new NextRequest("https://saarthi-demo.vercel.app/nurse", {
        headers: { cookie: `saarthi_session=${compressedNurseToken}`, host: "saarthi-demo.vercel.app" },
      }),
    );
    expect(compressedOk.status).toBe(200);
    expect(fallbackFetchMock).toHaveBeenCalledTimes(1);

    vi.stubGlobal("fetch", fetchMock);

    const expiredToken = signItsDangerousSession(
      { sub: "supervisor", role: "supervisor" },
      "unit-test-session-secret",
      -(9 * 3600),
    );
    const expiredRes = await middleware(
      new NextRequest("https://saarthi-demo.vercel.app/", {
        headers: { cookie: `saarthi_session=${expiredToken}`, host: "saarthi-demo.vercel.app" },
      }),
    );
    expect(expiredRes.status).toBe(307);
    expect(expiredRes.headers.get("location")).toContain("reason=expired");

    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("allows patient /call route without supervisor login", async () => {
    vi.stubEnv("NODE_ENV", "production");
    const req = new NextRequest("http://localhost:3000/call");
    const res = await middleware(req);
    expect(res.status).toBe(200);
    vi.unstubAllEnvs();
  });
});
