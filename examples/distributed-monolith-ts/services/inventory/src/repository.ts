import { randomUUID } from "node:crypto";
import { PoolClient } from "pg";
import { OrderLine, pool } from "@fernleaf/models";
import { allocate, StockLevel } from "./allocation";

export async function lockStock(client: PoolClient, skus: string[]): Promise<StockLevel[]> {
  const { rows } = await client.query(
    "SELECT sku, stock, reserved FROM products WHERE sku = ANY($1) FOR UPDATE",
    [skus],
  );
  return rows.map((r) => ({ sku: r.sku, stock: r.stock, reserved: r.reserved }));
}

export async function reserve(client: PoolClient, orderId: string, lines: OrderLine[]): Promise<string> {
  const levels = await lockStock(client, lines.map((l) => l.sku));
  const newReserved = allocate(levels, lines);
  for (const [sku, reserved] of newReserved) {
    await client.query("UPDATE products SET reserved = $1 WHERE sku = $2", [reserved, sku]);
  }
  const reservationId = randomUUID();
  await client.query(
    "INSERT INTO reservations (id, order_id, lines, created_at) VALUES ($1, $2, $3, NOW())",
    [reservationId, orderId, JSON.stringify(lines)],
  );
  return reservationId;
}

export async function release(client: PoolClient, reservationId: string): Promise<boolean> {
  const { rows } = await client.query(
    "DELETE FROM reservations WHERE id = $1 RETURNING lines",
    [reservationId],
  );
  if (rows.length === 0) return false;
  for (const line of rows[0].lines as OrderLine[]) {
    await client.query("UPDATE products SET reserved = reserved - $1 WHERE sku = $2", [line.quantity, line.sku]);
  }
  return true;
}

export async function alreadyProcessed(client: PoolClient, messageId: string): Promise<boolean> {
  const { rowCount } = await client.query(
    "INSERT INTO processed_messages (message_id, processed_at) VALUES ($1, NOW()) ON CONFLICT DO NOTHING",
    [messageId],
  );
  return rowCount === 0;
}

export async function getProduct(sku: string) {
  const { rows } = await pool.query(
    "SELECT sku, name, latin_name, price_cents, stock - reserved AS available, care_level FROM products WHERE sku = $1",
    [sku],
  );
  return rows[0];
}
