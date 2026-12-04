import { Order, OrderStatus, pool, withTransaction } from "@fernleaf/models";

export async function loadPrices(skus: string[]): Promise<Map<string, number>> {
  const { rows } = await pool.query(
    "SELECT sku, price_cents FROM products WHERE sku = ANY($1) AND active = TRUE",
    [skus],
  );
  return new Map(rows.map((r) => [r.sku as string, Number(r.price_cents)]));
}

export async function insertOrder(order: Order): Promise<void> {
  await withTransaction(async (client) => {
    await client.query(
      `INSERT INTO orders (id, customer_id, customer_email, shipping_address, status, total_cents,
                           reservation_id, payment_id, payment_status, created_at)
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)`,
      [
        order.id,
        order.customerId,
        order.customerEmail,
        JSON.stringify(order.shippingAddress),
        order.status,
        order.totalCents,
        order.reservationId,
        order.paymentId,
        order.paymentStatus,
        order.createdAt,
      ],
    );
    for (const line of order.lines) {
      await client.query(
        "INSERT INTO order_lines (order_id, sku, quantity, unit_price_cents) VALUES ($1, $2, $3, $4)",
        [order.id, line.sku, line.quantity, line.unitPriceCents],
      );
    }
  });
}

export async function findOrder(id: string, customerId: string): Promise<Order | undefined> {
  const { rows } = await pool.query(
    "SELECT * FROM orders WHERE id = $1 AND customer_id = $2",
    [id, customerId],
  );
  if (rows.length === 0) return undefined;
  const lines = await pool.query(
    "SELECT sku, quantity, unit_price_cents FROM order_lines WHERE order_id = $1",
    [id],
  );
  const r = rows[0];
  return {
    id: r.id,
    customerId: r.customer_id,
    customerEmail: r.customer_email,
    shippingAddress: r.shipping_address,
    lines: lines.rows.map((l) => ({ sku: l.sku, quantity: l.quantity, unitPriceCents: l.unit_price_cents })),
    status: r.status,
    totalCents: r.total_cents,
    reservationId: r.reservation_id,
    paymentId: r.payment_id,
    paymentStatus: r.payment_status,
    createdAt: r.created_at,
  };
}

export async function updateStatus(id: string, status: OrderStatus): Promise<void> {
  await pool.query("UPDATE orders SET status = $1 WHERE id = $2", [status, id]);
}
