import { NextRequest, NextResponse } from "next/server";

const PROTECTED_PREFIXES = ["/", "/reception", "/nurse", "/audit"];
const SESSION_SALT = "saarthi-console-auth";
const SESSION_MAX_AGE_SEC = 8 * 3600;

function resolveRequestOrigin(request: NextRequest): string {
  const hostHeader = request.headers.get("host");
  const forwardedHost = request.headers.get("x-forwarded-host");
  const chosenHost = hostHeader || forwardedHost || request.nextUrl.host || "127.0.0.1:3001";
  const forwardedProto = request.headers.get("x-forwarded-proto");
  const firstForwardedProto = forwardedProto?.split(",")[0]?.trim();
  const proto = firstForwardedProto
    ? `${firstForwardedProto.replace(/:$/, "")}:`
    : request.nextUrl.protocol || "http:";
  return `${proto}//${chosenHost}`;
}

function buildSameHostRedirect(
  request: NextRequest,
  pathname: string,
  params?: Record<string, string>,
): NextResponse {
  const target = new URL(`${resolveRequestOrigin(request)}${pathname}`);
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      target.searchParams.set(k, v);
    }
  }
  return NextResponse.redirect(target);
}

function fromBase64Url(segment: string): Uint8Array {
  const normalized = segment.replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized + "=".repeat((4 - (normalized.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

async function verifySignedSessionCookie(
  token: string,
  secret: string,
): Promise<{ sub?: string; role?: string; compressed?: boolean } | null> {
  const lastDot = token.lastIndexOf(".");
  if (lastDot <= 0) return null;
  const secondLastDot = token.lastIndexOf(".", lastDot - 1);
  if (secondLastDot <= 0) return null;

  const payloadPart = token.slice(0, secondLastDot);
  const tsPart = token.slice(secondLastDot + 1, lastDot);
  const sigPart = token.slice(lastDot + 1);
  const signedInput = token.slice(0, lastDot);

  try {
    const enc = new TextEncoder();
    const keyMaterial = await crypto.subtle.digest(
      "SHA-1",
      enc.encode(`${SESSION_SALT}signer${secret}`),
    );
    const hmacKey = await crypto.subtle.importKey(
      "raw",
      keyMaterial,
      { name: "HMAC", hash: "SHA-1" },
      false,
      ["verify"],
    );
    const sigBytes = fromBase64Url(sigPart);
    const sigBuffer = sigBytes.buffer.slice(sigBytes.byteOffset, sigBytes.byteOffset + sigBytes.byteLength) as ArrayBuffer;
    const valid = await crypto.subtle.verify(
      "HMAC",
      hmacKey,
      sigBuffer,
      enc.encode(signedInput),
    );
    if (!valid) return null;

    const tsBytes = fromBase64Url(tsPart);
    let issuedAtSec = 0;
    for (const b of tsBytes) {
      issuedAtSec = issuedAtSec * 256 + b;
    }
    const nowSec = Math.floor(Date.now() / 1000);
    if (nowSec - issuedAtSec > SESSION_MAX_AGE_SEC || issuedAtSec > nowSec + 60) {
      return null;
    }

    if (payloadPart.startsWith(".")) {
      // Cryptographically valid legacy zlib-compressed cookie: resolve claims via same-origin backend check
      return { compressed: true };
    }

    const rawBytes = fromBase64Url(payloadPart);
    const jsonText = new TextDecoder().decode(rawBytes);
    return JSON.parse(jsonText) as { sub?: string; role?: string };
  } catch {
    return null;
  }
}

export async function middleware(request: NextRequest) {
  const { pathname, searchParams } = request.nextUrl;

  if (
    pathname.startsWith("/_next") ||
    pathname.startsWith("/api") ||
    pathname.startsWith("/login") ||
    pathname.startsWith("/call") ||
    pathname === "/favicon.ico"
  ) {
    return NextResponse.next();
  }

  const requiresAuth =
    pathname === "/" || PROTECTED_PREFIXES.some((p) => p !== "/" && pathname.startsWith(p));
  if (!requiresAuth) {
    return NextResponse.next();
  }

  // Dev-only static SAMPLE preview bypass (NEVER permitted in production)
  const isDev = process.env.NODE_ENV !== "production" && process.env.VERCEL_ENV !== "production";
  if (isDev && pathname === "/" && searchParams.get("sample") === "1") {
    return NextResponse.next();
  }

  const sessionCookie = request.cookies.get("saarthi_session")?.value;
  if (!sessionCookie) {
    return buildSameHostRedirect(request, "/login", {
      next: pathname + request.nextUrl.search,
    });
  }

  let verifiedRole: string | null = null;
  let trySameOriginFallback = false;
  const sessionSecret = process.env.SESSION_SECRET?.trim();
  if (sessionSecret) {
    const claims = await verifySignedSessionCookie(sessionCookie, sessionSecret);
    if (claims?.role) {
      verifiedRole = String(claims.role);
    } else if (claims?.compressed) {
      trySameOriginFallback = true;
    } else {
      return buildSameHostRedirect(request, "/login", {
        next: pathname + request.nextUrl.search,
        reason: "expired",
      });
    }
  } else {
    trySameOriginFallback = true;
  }

  if (trySameOriginFallback) {
    try {
      const sameOrigin = resolveRequestOrigin(request);
      const authRes = await fetch(`${sameOrigin}/api/v1/auth/me`, {
        headers: { cookie: `saarthi_session=${sessionCookie}` },
        cache: "no-store",
      });
      if (authRes.ok) {
        const me = (await authRes.json().catch(() => ({}))) as { role?: string };
        verifiedRole = String(me.role || "supervisor");
      }
    } catch {
      // Backend unavailable -> fail closed
    }
  }

  if (verifiedRole) {
    const isNurse = verifiedRole === "nurse" || verifiedRole === "triage_nurse";
    if (pathname === "/" && verifiedRole !== "supervisor") {
      return buildSameHostRedirect(
        request,
        verifiedRole === "receptionist" ? "/reception" : "/nurse",
      );
    }
    if (pathname.startsWith("/reception") && verifiedRole !== "supervisor" && verifiedRole !== "receptionist") {
      return buildSameHostRedirect(request, "/nurse");
    }
    if (pathname.startsWith("/nurse") && verifiedRole !== "supervisor" && !isNurse) {
      return buildSameHostRedirect(request, "/reception");
    }
    return NextResponse.next();
  }

  return buildSameHostRedirect(request, "/login", {
    next: pathname + request.nextUrl.search,
    reason: "expired",
  });
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
