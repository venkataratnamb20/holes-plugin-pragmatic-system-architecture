import { randomUUID } from "node:crypto";
import { Router } from "express";
import { Order, PlaceOrderRequest } from "@fernleaf/models";
import { CustomerRequest, requireCustomer } from "./auth";
import { publish } from "./events";
import { reserveStock } from "./inventoryClient";
import { computeTotal, priceLines } from "./pricing";
import { findOrder, insertOrder, loadPrices, updateStatus } from "./repository";

export const router = Router();
router.use("/orders", requireCustomer);

router.post("/orders", async (req: CustomerRequest, res) => {
  const body = req.body as PlaceOrderRequest;
  const customerId = req.customerId!;
  try {
    const prices = await loadPrices(body.lines.map((l) => l.sku));
    const lines = priceLines(body.lines, prices);
    const totalCents = computeTotal(lines);
    const orderId = randomUUID();

    const reservation = await reserveStock(orderId, lines, totalCents, body.card);
    if (reservation.paymentStatus === "DECLINED") {
      return res.status(402).json({ error: "payment declined" });
    }

    const order: Order = {
      id: orderId,
      customerId,
      customerEmail: body.customerEmail,
      shippingAddress: body.shippingAddress,
      lines,
      status: "RESERVED",
      totalCents,
      reservationId: reservation.reservationId,
      paymentId: reservation.paymentId,
      paymentStatus: reservation.paymentStatus,
      createdAt: new Date().toISOString(),
    };
    await insertOrder(order);
    await publish({
      type: "order.placed",
      orderId,
      customerEmail: order.customerEmail,
      totalCents,
      reservationId: reservation.reservationId,
    });
    return res.status(201).json(order);
  } catch (err) {
    console.error("place order failed", (err as Error).message);
    return res.status(502).json({ error: "could not place order" });
  }
});

router.get("/orders/:id", async (req: CustomerRequest, res) => {
  const order = await findOrder(req.params.id, req.customerId!);
  return order ? res.json(order) : res.status(404).end();
});

router.post("/orders/:id/cancel", async (req: CustomerRequest, res) => {
  const order = await findOrder(req.params.id, req.customerId!);
  if (!order) return res.status(404).end();
  if (order.status === "SHIPPED" || order.status === "CANCELLED") {
    return res.status(409).json({ error: `order is ${order.status}` });
  }
  await updateStatus(order.id, "CANCELLED");
  await publish({
    type: "order.cancelled",
    orderId: order.id,
    reservationId: order.reservationId!,
    paymentId: order.paymentId,
  });
  return res.status(202).json({ status: "CANCELLED" });
});
