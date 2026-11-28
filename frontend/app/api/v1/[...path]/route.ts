import type { NextRequest } from "next/server";
import { forward } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const sub = path.map(encodeURIComponent).join("/");
  return forward(`/api/v1/${sub}${req.nextUrl.search}`, req.signal);
}
