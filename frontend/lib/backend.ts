// Server-side only: forwards a request to FastAPI. The browser only ever talks
// to this Next app, so CORS stays out of the picture and production just
// sets BACKEND_URL (e.g. the Railway/Render URL).
//
// Route handlers rather than next.config rewrites: the rewrite proxy was
// truncating the ~0.5 MB /backtest response (ECONNRESET after ~19s) while a
// plain fetch of the same URL takes ~200ms.
const BACKEND_URL = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

export async function forward(path: string, signal: AbortSignal, init?: RequestInit): Promise<Response> {
  const url = `${BACKEND_URL}${path}`;
  try {
    const res = await fetch(url, { cache: "no-store", ...init, signal });
    return new Response(await res.arrayBuffer(), {
      status: res.status,
      headers: { "content-type": res.headers.get("content-type") ?? "application/json" },
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") return new Response(null, { status: 499 });
    return Response.json({ detail: `Backend unreachable at ${BACKEND_URL}` }, { status: 502 });
  }
}
