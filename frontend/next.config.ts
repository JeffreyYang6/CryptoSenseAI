import type { NextConfig } from "next";

// API calls are proxied to FastAPI by the route handlers in app/api/v1 and
// app/backend-health (see lib/backend.ts); point them elsewhere with BACKEND_URL.
const nextConfig: NextConfig = {};

export default nextConfig;
