/** Paddle Billing boundary. Prices are one-time service purchases, not stored value. */
export interface PaddleOrder {
  order_id: string;
  plan_id: "plus" | "pro";
  amount_cny_fen: number;
}

export interface PaddleConfig {
  environment: "sandbox" | "live";
  apiKey: string;
  priceIds: Record<PaddleOrder["plan_id"], string>;
  checkoutUrl: string;
}

type RecordValue = Record<string, unknown>;
function record(value: unknown): value is RecordValue {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export async function verifyPaddleSignature(
  raw: string, header: string, secret: string, now = Date.now(),
): Promise<boolean> {
  const fields = header.split(";").map((part) => part.trim().split("="));
  const timestamps = fields.filter(([key]) => key === "ts");
  const timestamp = timestamps[0]?.[1] ?? "";
  const signatures = fields.filter(([key]) => key === "h1").map(([, value]) => value);
  if (!secret || timestamps.length !== 1 || !/^\d+$/u.test(timestamp)
    || Math.abs(now / 1000 - Number(timestamp)) > 5) return false;
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
  const payload = new TextEncoder().encode(`${timestamp}:${raw}`);
  for (const hex of signatures) {
    if (!/^[0-9a-f]{64}$/iu.test(hex)) continue;
    const bytes = Uint8Array.from(hex.match(/../gu)!, (pair) => parseInt(pair, 16));
    if (await crypto.subtle.verify("HMAC", key, bytes, payload)) return true;
  }
  return false;
}

export function completedPaddleOrder(
  event: unknown, order: PaddleOrder, transactionId: string,
): { eventId: string; transactionId: string } | null {
  if (!record(event) || event.event_type !== "transaction.completed"
    || typeof event.event_id !== "string" || !/^evt_[a-z0-9]+$/u.test(event.event_id)
    || !record(event.data)) return null;
  const data = event.data;
  const custom = record(data.custom_data) ? data.custom_data : {};
  const items = Array.isArray(data.items) ? data.items : [];
  const item = record(items[0]) ? items[0] : {};
  const price = record(item.price) ? item.price : {};
  const unit = record(price.unit_price) ? price.unit_price : {};
  const details = record(data.details) ? data.details : {};
  const totals = record(details.totals) ? details.totals : {};
  const payments = Array.isArray(data.payments) ? data.payments : [];
  if (data.id !== transactionId || !/^txn_[a-z0-9]+$/u.test(transactionId)
    || data.status !== "completed" || data.collection_mode !== "automatic"
    || data.currency_code !== "CNY" || data.subscription_id != null
    || custom.order_id !== order.order_id || custom.plan_id !== order.plan_id
    || items.length !== 1 || item.quantity !== 1 || price.billing_cycle != null
    || unit.currency_code !== "CNY" || unit.amount !== String(order.amount_cny_fen)
    || totals.subtotal !== String(order.amount_cny_fen) || totals.discount !== "0"
    || totals.credit !== "0" || data.discount_id != null
    || !payments.some((payment) => record(payment) && payment.status === "captured")) return null;
  return { eventId: event.event_id, transactionId };
}

export class PaddleClient {
  constructor(private config: PaddleConfig, private request: typeof fetch = fetch) {}

  private async api(path: string, body?: unknown): Promise<RecordValue> {
    const host = this.config.environment === "sandbox" ? "sandbox-api.paddle.com" : "api.paddle.com";
    const response = await this.request(`https://${host}${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: { Authorization: `Bearer ${this.config.apiKey}`, "Content-Type": "application/json", "Paddle-Version": "1" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(25_000),
    });
    if (!response.ok) throw new Error(`Paddle request failed (${response.status})`);
    const result: unknown = await response.json();
    if (!record(result) || !record(result.data)) throw new Error("Paddle returned an invalid response");
    return result.data;
  }

  async createCheckout(order: PaddleOrder): Promise<string> {
    const priceId = this.config.priceIds[order.plan_id];
    if (!/^pri_[a-z0-9]+$/u.test(priceId)) throw new Error("Paddle price is not configured");
    const price = await this.api(`/prices/${priceId}`);
    const unit = record(price.unit_price) ? price.unit_price : {};
    // The displayed catalogue remains authoritative. Never turn a monthly
    // manual purchase into a recurring debit or silently change its currency.
    if (price.status !== "active" || price.billing_cycle != null || price.trial_period != null
      || unit.currency_code !== "CNY" || unit.amount !== String(order.amount_cny_fen)
      || price.tax_mode !== "external"
      || (Array.isArray(price.unit_price_overrides) && price.unit_price_overrides.length > 0)) {
      throw new Error("Paddle price does not match the published one-time plan");
    }
    const data = await this.api("/transactions", {
      items: [{ price_id: priceId, quantity: 1 }], collection_mode: "automatic", currency_code: "CNY",
      custom_data: { order_id: order.order_id, plan_id: order.plan_id },
      checkout: { url: this.config.checkoutUrl },
    });
    if (typeof data.id !== "string" || !/^txn_[a-z0-9]+$/u.test(data.id)) {
      throw new Error("Paddle did not return a transaction");
    }
    return data.id;
  }
}
