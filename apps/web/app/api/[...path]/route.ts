import { NextRequest } from "next/server";

export const dynamic = "force-dynamic";

async function proxy(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  const apiBase = (process.env.AGENTSCOPE_API_URL || "http://127.0.0.1:4318").replace(/\/+$/, "");
  const target = `${apiBase}/api/${path.join("/")}${request.nextUrl.search}`;

  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const accept = request.headers.get("accept");
  if (accept) headers.set("accept", accept);
  const token = request.headers.get("x-agentscope-token");
  if (token) headers.set("x-agentscope-token", token);
  headers.set("origin", request.nextUrl.origin);

  const method = request.method;
  const body = method === "GET" || method === "HEAD" ? undefined : await request.arrayBuffer();

  const upstream = await fetch(target, {
    method,
    headers,
    body,
    cache: "no-store",
  });

  const respHeaders = new Headers();
  const upType = upstream.headers.get("content-type");
  if (upType) respHeaders.set("content-type", upType);
  const disp = upstream.headers.get("content-disposition");
  if (disp) respHeaders.set("content-disposition", disp);
  const cc = upstream.headers.get("cache-control");
  if (cc) respHeaders.set("cache-control", cc);

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: respHeaders,
  });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
