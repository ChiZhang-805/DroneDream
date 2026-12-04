import { messagesFor, parseAnswer, parseQuestion, retrieve } from "./core.ts";

type Dependencies = { env: (name: string) => string | undefined; fetch: typeof fetch; now: () => Date };
const allowedOrigins = new Set(["https://getdronedream.com", "https://www.getdronedream.com"]);
export async function handleConsultation(request: Request, deps: Dependencies): Promise<Response> {
  const origin = request.headers.get("origin") || "";
  const headers = { "Content-Type": "application/json", "Cache-Control": "no-store", "Vary": "Origin", "Access-Control-Allow-Origin": allowedOrigins.has(origin) ? origin : "https://getdronedream.com", "Access-Control-Allow-Headers": "content-type, apikey", "Access-Control-Allow-Methods": "POST, OPTIONS" };
  const reply = (status: number, code: string) => new Response(JSON.stringify({ error: code }), { status, headers });
  if (!allowedOrigins.has(origin)) return reply(403, "ORIGIN_NOT_ALLOWED");
  if (request.method === "OPTIONS") return new Response(null, { status: 204, headers });
  if (request.method !== "POST") return reply(405, "METHOD_NOT_ALLOWED");
  if (!request.headers.get("content-type")?.startsWith("application/json")) return reply(415, "JSON_REQUIRED");
  if (Number(request.headers.get("content-length")) > 18000) return reply(413, "TOO_LARGE");
  let input;
  try {
    const reader = request.body?.getReader(); if (!reader) return reply(400, "INVALID_QUESTION");
    const parts: Uint8Array[] = []; let length = 0;
    while (true) { const { done, value } = await reader.read(); if (done) break; length += value.length; if (length > 18000) { await reader.cancel(); return reply(413, "TOO_LARGE"); } parts.push(value); }
    const bytes = new Uint8Array(length); let offset = 0; for (const part of parts) { bytes.set(part, offset); offset += part.length; }
    input = parseQuestion(JSON.parse(new TextDecoder().decode(bytes)));
  } catch { return reply(400, "INVALID_QUESTION"); }
  // Project-specific credential only. No fallback to another purpose or personal account.
  const key = deps.env("DEEPSEEK_API_KEY_DroneDream");
  const service = deps.env("SUPABASE_SERVICE_ROLE_KEY");
  const database = deps.env("SUPABASE_URL");
  if (!key || !service || !database) return reply(503, "NOT_CONFIGURED");
  try {
    const day = deps.now().toISOString().slice(0, 10);
    // Only daily keyed hashes are stored; raw network addresses and messages are not persisted.
    const address = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "unknown";
    const hmacKey = await crypto.subtle.importKey("raw", new TextEncoder().encode(service), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const hash = [...new Uint8Array(await crypto.subtle.sign("HMAC", hmacKey, new TextEncoder().encode(`${day}:${address}`)))].map(b => b.toString(16).padStart(2, "0")).join("");
    const reservation = await deps.fetch(`${database}/rest/v1/rpc/reserve_coco_consultation`, { method: "POST", headers: { apikey: service, Authorization: `Bearer ${service}`, "Content-Type": "application/json" }, body: JSON.stringify({ p_visitor: hash }), signal: AbortSignal.timeout(5000) });
    if (!reservation.ok) return reply(503, "LIMIT_SERVICE_UNAVAILABLE");
    if (await reservation.json() !== true) return reply(429, "FREE_LIMIT_REACHED");
    const chunks = retrieve(input);
    const response = await deps.fetch("https://api.deepseek.com/chat/completions", {
      method: "POST", headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({ model: "deepseek-chat", messages: messagesFor(input, chunks), response_format: { type: "json_object" }, max_tokens: 650, temperature: .2, stream: false }),
      signal: AbortSignal.timeout(35000),
    });
    if (!response.ok) return reply(503, "MODEL_UNAVAILABLE");
    const payload = await response.json();
    if (payload.choices?.[0]?.finish_reason !== "stop") return reply(502, "INCOMPLETE_ANSWER");
    const answer = parseAnswer(payload.choices[0].message.content, chunks);
    return new Response(JSON.stringify(answer), { status: 200, headers });
  } catch { return reply(503, "CONSULTATION_UNAVAILABLE"); }
}
// Importable in Node tests; deployed by the Supabase Deno runtime.
const runtime = (globalThis as unknown as { Deno?: { env: { get(name: string): string | undefined }; serve(handler: (request: Request) => Promise<Response>): void } }).Deno;
if (runtime) runtime.serve(request => handleConsultation(request, { env: name => runtime.env.get(name), fetch, now: () => new Date() }));
