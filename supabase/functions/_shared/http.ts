// What both functions need: JSON answers, CORS, and calls to the database as the server.

export const CORS = {
  "Access-Control-Allow-Origin": "*", // nothing here relies on cookies
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
};

export const json = (body: unknown, status = 200) =>
  Response.json(body, { status, headers: { ...CORS, "Cache-Control": "no-store" } });

export class Refused extends Error {
  constructor(readonly status: number, code: string) {
    super(code);
  }
}

const URL_ = Deno.env.get("SUPABASE_URL")!;

function serverKey(): string {
  const keys = Deno.env.get("SUPABASE_SECRET_KEYS");
  if (keys) {
    const first = Object.values(JSON.parse(keys))[0];
    if (typeof first === "string") return first;
  }
  return Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
}
const KEY = serverKey();

/** Call a database function that only the server may call. */
export async function rpc<T>(name: string, args: object): Promise<T> {
  const r = await fetch(`${URL_}/rest/v1/rpc/${name}`, {
    method: "POST",
    headers: {
      apikey: KEY,
      ...(KEY.startsWith("eyJ") && { Authorization: `Bearer ${KEY}` }), // a legacy key
      "Content-Type": "application/json",
    },
    body: JSON.stringify(args),
  });
  const body = await r.json().catch(() => null);
  if (r.ok) return body as T;
  // P0001: refused on purpose, with a code that is part of the API.
  if (body?.code === "P0001") throw new Refused(body.message === "unauthorized" ? 401 : 409, body.message);
  if (r.status === 400) throw new Refused(400, "invalid");
  throw new Error(`database function ${name}: ${r.status} ${body?.code ?? ""}`);
}

/** The id of the signed-in user who sent the request. */
export async function userOf(req: Request): Promise<string> {
  const authorization = req.headers.get("Authorization") ?? "";
  if (!authorization) throw new Refused(401, "unauthorized");
  const r = await fetch(`${URL_}/auth/v1/user`, { headers: { apikey: KEY, Authorization: authorization } });
  if (!r.ok) throw new Refused(401, "unauthorized");
  return (await r.json()).id;
}

const MAX_BODY = 1_000_000;

export async function body(req: Request): Promise<Record<string, unknown>> {
  const text = await req.text();
  if (text.length > MAX_BODY) throw new Refused(413, "too_large");
  try {
    const value = text ? JSON.parse(text) : {};
    if (value && typeof value === "object" && !Array.isArray(value)) return value;
  } catch { /* below */ }
  throw new Refused(400, "invalid");
}

export function serve(handle: (req: Request) => Promise<Response>): void {
  Deno.serve(async (req) => {
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
    try {
      return await handle(req);
    } catch (e) {
      if (e instanceof Refused) return json({ error: e.message }, e.status);
      console.error((e as Error).message); // never a request body: it holds student code
      return json({ error: "server_error" }, 500);
    }
  });
}
