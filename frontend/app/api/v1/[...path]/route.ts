import type { NextRequest } from "next/server";
import { forward } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const sub = path.map(encodeURIComponent).join("/");
  return forward(`/api/v1/${sub}${req.nextUrl.search}`, req.signal);
}

// Bot control (pause/resume, run now). The API key comes from the browser,
// typed in by the user: the server never injects it, so a public deployment
// of this frontend can't be used to control the bot without the key.
export async function POST(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const sub = path.map(encodeURIComponent).join("/");
  const headers: Record<string, string> = { "content-type": "application/json" };
  const key = req.headers.get("x-api-key");
  if (key) headers["x-api-key"] = key;
  return forward(`/api/v1/${sub}${req.nextUrl.search}`, req.signal, {
    method: "POST",
    headers,
    body: await req.text(),
  });
}
