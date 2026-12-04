import { randomUUID } from "node:crypto";
import { Payment, PaymentStatus, pool, withTransaction } from "@fernleaf/models";

export async function recordPayment(
  orderId: string,
  amountCents: number,
  status: PaymentStatus,
  gatewayReference: string,
  cardLast4: string,
): Promise<Payment> {
  const payment: Payment = {
    id: randomUUID(),
    orderId,
    amountCents,
    status,
    gatewayReference,
    cardLast4,
    createdAt: new Date().toISOString(),
  };
  await pool.query(
    `INSERT INTO payments (id, order_id, amount_cents, status, gateway_reference, card_last4, created_at)
     VALUES ($1, $2, $3, $4, $5, $6, $7)`,
    [payment.id, orderId, amountCents, status, gatewayReference, cardLast4, payment.createdAt],
  );
  return payment;
}

export async function markCaptured(gatewayReference: string): Promise<void> {
  await withTransaction(async (client) => {
    const { rows } = await client.query(
      "UPDATE payments SET status = 'CAPTURED' WHERE gateway_reference = $1 RETURNING order_id",
      [gatewayReference],
    );
    if (rows.length === 0) return;
    await client.query(
      "UPDATE orders SET status = 'PAID', payment_status = 'CAPTURED' WHERE id = $1",
      [rows[0].order_id],
    );
  });
}
