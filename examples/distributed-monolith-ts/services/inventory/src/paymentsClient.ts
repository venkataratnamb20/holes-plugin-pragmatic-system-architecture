import { CardDetails } from "@fernleaf/models";

const PAYMENTS_URL = process.env.PAYMENTS_URL ?? "http://payments:3002";

export interface AuthorizationResult {
  paymentId: string;
  status: "AUTHORIZED" | "DECLINED";
}

export async function authorizePayment(
  orderId: string,
  amountCents: number,
  card: CardDetails,
): Promise<AuthorizationResult> {
  const res = await fetch(`${PAYMENTS_URL}/payments/authorize`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ orderId, amountCents, card }),
  });
  if (!res.ok) {
    throw new Error(`payments responded ${res.status}`);
  }
  return (await res.json()) as AuthorizationResult;
}
