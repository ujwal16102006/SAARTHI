import { describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { middleware } from "@/middleware";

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

  it("enforces RBAC route redirects for authenticated receptionist and nurse roles", async () => {
    vi.stubEnv("NODE_ENV", "development");

    const fetchMock = vi.fn().mockImplementation(async (_url, init?: RequestInit) => {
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

  it("allows patient /call route without supervisor login", async () => {
    vi.stubEnv("NODE_ENV", "production");
    const req = new NextRequest("http://localhost:3000/call");
    const res = await middleware(req);
    expect(res.status).toBe(200);
    vi.unstubAllEnvs();
  });
});
