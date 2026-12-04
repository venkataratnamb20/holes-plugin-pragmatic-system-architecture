import { CardDetails, OrderLine } from "@fernleaf/models";

const INVENTORY_URL = process.env.INVENTORY_URL ?? "http://inventory:3001";

export interface ReservationResult {
  reservationId: string;
  paymentId: string;
  paymentStatus: "AUTHORIZED" | "DECLINED";
}

/** Reserves stock; inventory also authorises the payment so that we never reserve unpaid stock. */
export async function reserveStock(
  orderId: string,
  lines: OrderLine[],
  totalCents: number,
  card: CardDetails,
): Promise<ReservationResult> {
  const res = await fetch(`${INVENTORY_URL}/reservations`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ orderId, lines, totalCents, card }),
  });
  if (!res.ok) {
    throw new Error(`inventory responded ${res.status}`);
  }
  return (await res.json()) as ReservationResult;
}

export async function releaseStock(reservationId: string): Promise<void> {
  await fetch(`${INVENTORY_URL}/reservations/${reservationId}`, { method: "DELETE" });
}
