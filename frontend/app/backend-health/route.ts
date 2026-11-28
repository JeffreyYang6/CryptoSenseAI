import type { NextRequest } from "next/server";
import { forward } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  return forward("/health", req.signal);
}
