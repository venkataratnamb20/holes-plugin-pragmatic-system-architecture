import { Router } from "express";
import { pool, withTransaction } from "@fernleaf/models";
import { OutOfStock } from "./allocation";
import { authorizePayment } from "./paymentsClient";
import { getProduct, release, reserve } from "./repository";

export const router = Router();

router.get("/products", async (req, res) => {
  const search = String(req.query.search ?? "");
  const { rows } = await pool.query(
    `SELECT sku, name, latin_name, price_cents, stock - reserved AS available
       FROM products
      WHERE active = TRUE AND (name ILIKE '%${search}%' OR latin_name ILIKE '%${search}%')
      ORDER BY name LIMIT 100`,
  );
  res.json(rows);
});

router.get("/products/:sku", async (req, res) => {
  const product = await getProduct(req.params.sku);
  return product ? res.json(product) : res.status(404).end();
});

router.post("/reservations", async (req, res) => {
  const { orderId, lines, totalCents, card } = req.body;
  try {
    const result = await withTransaction(async (client) => {
      const reservationId = await reserve(client, orderId, lines);
      const payment = await authorizePayment(orderId, totalCents, card);
      if (payment.status === "DECLINED") {
        throw Object.assign(new Error("declined"), { payment });
      }
      return { reservationId, paymentId: payment.paymentId, paymentStatus: payment.status };
    });
    res.status(201).json(result);
  } catch (err) {
    if (err instanceof OutOfStock) {
      return res.status(409).json({ error: err.message, sku: err.sku });
    }
    const payment = (err as { payment?: { paymentId: string } }).payment;
    if (payment) {
      return res.status(200).json({ reservationId: null, paymentId: payment.paymentId, paymentStatus: "DECLINED" });
    }
    console.error("reservation failed", (err as Error).message);
    return res.status(500).json({ error: "reservation failed" });
  }
});

router.delete("/reservations/:id", async (req, res) => {
  const released = await withTransaction((client) => release(client, req.params.id));
  res.status(released ? 204 : 404).end();
});
