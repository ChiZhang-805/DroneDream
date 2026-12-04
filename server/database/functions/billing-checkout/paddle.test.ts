import { completedPaddleOrder, PaddleClient, verifyPaddleSignature } from "./paddle.ts";

function assert(value: unknown, message: string): asserts value {
  if (!value) throw new Error(message);
}

const order = { order_id: "order-1", plan_id: "plus" as const, amount_cny_fen: 3900 };
const transactionId = "txn_example";

function completed() {
  return {
    event_type: "transaction.completed", event_id: "evt_example",
    data: {
      id: transactionId, status: "completed", collection_mode: "automatic",
      currency_code: "CNY", subscription_id: null, discount_id: null,
      custom_data: { order_id: order.order_id, plan_id: order.plan_id },
      items: [{ quantity: 1, price: {
        billing_cycle: null, unit_price: { currency_code: "CNY", amount: "3900" },
      } }],
      details: { totals: { subtotal: "3900", discount: "0", credit: "0", tax: "300", total: "4200" } },
      payments: [{ status: "captured" }],
    },
  };
}

async function sign(raw: string, timestamp: number, secret = "sandbox-secret") {
  const encode = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", encode.encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const bytes = new Uint8Array(await crypto.subtle.sign("HMAC", key, encode.encode(`${timestamp}:${raw}`)));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

Deno.test("Paddle authenticates the exact raw body and allows signing-secret rotation", async () => {
  const now = Date.parse("2026-11-13T12:00:00Z");
  const raw = JSON.stringify(completed());
  const signature = await sign(raw, now / 1000);
  const header = `ts=${now / 1000};h1=${"0".repeat(64)};h1=${signature}`;
  assert(await verifyPaddleSignature(raw, header, "sandbox-secret", now), "current signature should match");
  assert(!await verifyPaddleSignature(raw + " ", header, "sandbox-secret", now), "body mutations must fail");
  assert(!await verifyPaddleSignature(raw, header, "wrong-secret", now), "a different endpoint secret must fail");
  assert(!await verifyPaddleSignature(raw, header, "sandbox-secret", now + 6000), "stale replay must fail");
  assert(!await verifyPaddleSignature(raw, header + ";ts=1", "sandbox-secret", now), "ambiguous timestamp must fail");
});

Deno.test("Paddle completed purchase matches server order while allowing provider-added tax", () => {
  const result = completedPaddleOrder(completed(), order, transactionId);
  assert(result?.eventId === "evt_example", "the exact completed purchase should be recognized");
  assert(!completedPaddleOrder(completed(), order, "txn_other"), "another transaction must not grant this order");
  assert(!completedPaddleOrder(completed(), { ...order, amount_cny_fen: 12900 }, transactionId), "wrong price must fail");
  assert(!completedPaddleOrder(completed(), { ...order, plan_id: "pro" }, transactionId), "wrong plan must fail");
});

Deno.test("Paddle pending, unrelated, discounted, recurring and unpaid events do not grant access", () => {
  const mutations: Array<(event: ReturnType<typeof completed>) => void> = [
    (event) => { event.event_type = "transaction.updated"; },
    (event) => { event.data.status = "ready"; },
    (event) => { event.data.custom_data.order_id = "another-order"; },
    (event) => { event.data.currency_code = "USD"; },
    (event) => { event.data.items[0].quantity = 2; },
    (event) => { event.data.items[0].price.unit_price.amount = "12900"; },
    (event) => { event.data.details.totals.discount = "100"; },
    (event) => { event.data.details.totals.credit = "3900"; },
    (event) => { event.data.payments = [{ status: "authorized" }]; },
    (event) => { event.data.payments = []; },
    (event) => { Object.assign(event.data, { subscription_id: "sub_example" }); },
    (event) => { Object.assign(event.data.items[0].price, { billing_cycle: { interval: "month", frequency: 1 } }); },
  ];
  for (const mutate of mutations) {
    const event = completed();
    mutate(event);
    assert(!completedPaddleOrder(event, order, transactionId), `unexpected grant for ${JSON.stringify(event)}`);
  }
});

const price = {
  status: "active", billing_cycle: null, trial_period: null, tax_mode: "external",
  unit_price: { currency_code: "CNY", amount: "3900" }, unit_price_overrides: [],
};
const config = {
  environment: "sandbox" as const, apiKey: "sandbox-api-key",
  priceIds: { plus: "pri_plus", pro: "pri_pro" }, checkoutUrl: "https://example.test/pricing",
};

Deno.test("Paddle creates one-time checkout using the configured price and server-owned order", async () => {
  const requests: Array<{ url: string; init: RequestInit | undefined }> = [];
  const request: typeof fetch = (input, init) => {
    requests.push({ url: String(input), init });
    return Promise.resolve(Response.json({ data: requests.length === 1 ? price : { id: transactionId } }));
  };
  assert(await new PaddleClient(config, request).createCheckout(order) === transactionId, "transaction id should be returned");
  assert(requests[0].url === "https://sandbox-api.paddle.com/prices/pri_plus", "price must be fetched in sandbox");
  const body = JSON.parse(String(requests[1].init?.body));
  assert(body.items[0].price_id === "pri_plus" && body.items[0].quantity === 1, "price must be server selected");
  assert(body.currency_code === "CNY" && body.custom_data.order_id === order.order_id, "checkout must bind server order");
  assert(body.checkout.url === config.checkoutUrl, "payment link must use the approved website");
});

Deno.test("Paddle price mismatch prevents transaction creation", async () => {
  for (const changed of [
    { ...price, unit_price: { currency_code: "USD", amount: "3900" } },
    { ...price, billing_cycle: { interval: "month", frequency: 1 } },
    { ...price, trial_period: { interval: "day", frequency: 7 } },
    { ...price, status: "archived" },
    { ...price, tax_mode: "internal" },
    { ...price, unit_price_overrides: [{ country_codes: ["US"], unit_price: { currency_code: "USD", amount: "3900" } }] },
  ]) {
    let calls = 0;
    const request: typeof fetch = () => {
      calls++;
      return Promise.resolve(Response.json({ data: changed }));
    };
    let rejected = false;
    try { await new PaddleClient(config, request).createCheckout(order); } catch { rejected = true; }
    assert(rejected && calls === 1, "mismatched price must stop before POST /transactions");
  }
});

Deno.test("Paddle errors do not expose provider bodies or API credentials", async () => {
  const request: typeof fetch = () => Promise.resolve(new Response("private provider payload", { status: 403 }));
  let message = "";
  try { await new PaddleClient(config, request).createCheckout(order); } catch (error) { message = String(error); }
  assert(message.includes("403") && !message.includes("private provider payload") && !message.includes(config.apiKey),
    "only sanitized status should escape the provider boundary");
});
