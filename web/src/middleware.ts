import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000";
const PROTECTED_PREFIXES = ["/", "/reception", "/nurse", "/audit"];

function buildSameHostRedirect(
  request: NextRequest,
  pathname: string,
  params?: Record<string, string>,
): NextResponse {
  const hostHeader = request.headers.get("host");
  const forwardedHost = request.headers.get("x-forwarded-host");
  const chosenHost =
    hostHeader ||
    forwardedHost ||
    request.nextUrl.host ||
    "127.0.0.1:3001";
  const forwardedProto = request.headers.get("x-forwarded-proto");
  const proto = forwardedProto
    ? `${forwardedProto.replace(/:$/, "")}:`
    : request.nextUrl.protocol || "http:";

  const target = new URL(`${proto}//${chosenHost}${pathname}`);
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      target.searchParams.set(k, v);
    }
  }
  return NextResponse.redirect(target);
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
  const isDev = process.env.NODE_ENV !== "production";
  if (isDev && pathname === "/" && searchParams.get("sample") === "1") {
    return NextResponse.next();
  }

  const sessionCookie = request.cookies.get("saarthi_session")?.value;
  if (!sessionCookie) {
    return buildSameHostRedirect(request, "/login", {
      next: pathname + request.nextUrl.search,
    });
  }

  try {
    const authRes = await fetch(`${BACKEND_URL}/api/v1/auth/me`, {
      headers: { cookie: `saarthi_session=${sessionCookie}` },
      cache: "no-store",
    });
    if (authRes.ok) {
      const me = (await authRes.json().catch(() => ({}))) as { role?: string };
      const role = String(me.role || "supervisor");
      const isNurse = role === "nurse" || role === "triage_nurse";
      if (pathname === "/" && role !== "supervisor") {
        return buildSameHostRedirect(
          request,
          role === "receptionist" ? "/reception" : "/nurse",
        );
      }
      if (pathname.startsWith("/reception") && role !== "supervisor" && role !== "receptionist") {
        return buildSameHostRedirect(request, "/nurse");
      }
      if (pathname.startsWith("/nurse") && role !== "supervisor" && !isNurse) {
        return buildSameHostRedirect(request, "/reception");
      }
      return NextResponse.next();
    }
  } catch {
    // Backend unavailable -> fail closed
  }

  return buildSameHostRedirect(request, "/login", {
    next: pathname + request.nextUrl.search,
    reason: "expired",
  });
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
