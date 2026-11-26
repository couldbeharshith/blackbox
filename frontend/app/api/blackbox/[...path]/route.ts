import { NextRequest, NextResponse } from "next/server";

const reads = /^(overview|metrics|logs|traces(?:\/[0-9a-f]{32})?|hero-trace|infrastructure|pipeline|experiments|traffic)$/;
const writes = /^(experiments(?:\/[0-9a-f-]{36}\/stop)?|traffic|requests)$/;

async function proxy(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  const route = path.join("/");
  const isWrite = request.method === "POST";
  if (!(isWrite ? writes : reads).test(route)) {
    return NextResponse.json({ detail: "Endpoint not found" }, { status: 404 });
  }
  const origin = request.headers.get("origin");
  const forwardedHost = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  if (isWrite && origin && new URL(origin).host !== forwardedHost) {
    return NextResponse.json({ detail: "Use the dashboard to submit this request" }, { status: 403 });
  }
  const backend = process.env.BLACKBOX_CONTROL_URL ?? "http://127.0.0.1:8100";
  try {
    const response = await fetch(`${backend}/api/${route}${request.nextUrl.search}`, {
      method: request.method,
      signal: AbortSignal.timeout(12000),
      cache: "no-store",
      ...(isWrite ? { body: await request.text(), headers: { "Content-Type": "application/json" } } : {}),
    });
    return new NextResponse(response.body, {
      status: response.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch {
    return NextResponse.json({ detail: "The BLACKBOX control API is unavailable" }, { status: 503 });
  }
}

export const GET = proxy;
export const POST = proxy;
