import path from "path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  devIndicators: false,
  skipMiddlewareUrlNormalize: true,
  outputFileTracingRoot: path.join(__dirname),
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "SAMEORIGIN" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
    ];
  },
  async rewrites() {
    // On Vercel Services, vercel.json handles /api/* and /health routing cleanly at the edge.
    // Reading runtime bindings inside next.config.ts is intentionally skipped on Vercel.
    if (process.env.VERCEL) {
      return [];
    }
    const localBackendUrl = (process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
    return [
      {
        source: "/api/v1/:path*",
        destination: `${localBackendUrl}/api/v1/:path*`,
      },
      {
        source: "/health",
        destination: `${localBackendUrl}/health`,
      },
    ];
  },
};

export default nextConfig;
