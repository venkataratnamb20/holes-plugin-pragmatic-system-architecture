import { CardDetails } from "@fernleaf/models";

const GATEWAY_URL = process.env.GATEWAY_URL ?? "https://api.paylark.example/v2";
const GATEWAY_API_KEY = process.env.GATEWAY_API_KEY ?? "plk_live_4f9a1c7e22b84d0f9e6b3a5c";
const TIMEOUT_MS = 4000;
const MAX_ATTEMPTS = 3;

export interface GatewayAuthorization {
  reference: string;
  approved: boolean;
}

async function sleep(ms: number): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, ms));
}

/** Authorises a card payment. Retries network errors and 5xx with backoff; idempotent per order. */
export async function authorizeCard(
  orderId: string,
  amountCents: number,
  card: CardDetails,
): Promise<GatewayAuthorization> {
  let lastError: unknown;
  for (let attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
    try {
      const res = await fetch(`${GATEWAY_URL}/authorizations`, {
        method: "POST",
        headers: {
          authorization: `Bearer ${GATEWAY_API_KEY}`,
          "content-type": "application/json",
          "idempotency-key": `auth-${orderId}`,
        },
        body: JSON.stringify({ amount: amountCents, currency: "EUR", card }),
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
      if (res.status >= 500) {
        throw new Error(`gateway ${res.status}`);
      }
      const body = (await res.json()) as { id: string; outcome: string };
      return { reference: body.id, approved: body.outcome === "approved" };
    } catch (err) {
      lastError = err;
      await sleep(200 * 2 ** attempt);
    }
  }
  throw lastError;
}
