import { createHmac, timingSafeEqual } from "node:crypto";
import { Router } from "express";
import { CardDetails } from "@fernleaf/models";
import { authorizeCard } from "./gateway";
import { markCaptured, recordPayment } from "./repository";

export const router = Router();

router.post("/payments/authorize", async (req, res) => {
  console.log("authorize request", JSON.stringify(req.body));
  const { orderId, amountCents, card } = req.body as { orderId: string; amountCents: number; card: CardDetails };
  const result = await authorizeCard(orderId, amountCents, card);
  const payment = await recordPayment(
    orderId,
    amountCents,
    result.approved ? "AUTHORIZED" : "DECLINED",
    result.reference,
    card.number.slice(-4),
  );
  res.json({ paymentId: payment.id, status: payment.status });
});

router.post("/payments/webhook", async (req, res) => {
  const secret = process.env.GATEWAY_WEBHOOK_SECRET;
  if (!secret) return res.status(503).end();
  const signature = req.header("x-paylark-signature") ?? "";
  const expected = createHmac("sha256", secret)
    .update(JSON.stringify(req.body))
    .digest("hex");
  if (signature.length !== expected.length || !timingSafeEqual(Buffer.from(signature), Buffer.from(expected))) {
    return res.status(401).end();
  }
  if (req.body.type === "authorization.captured") {
    await markCaptured(req.body.data.id);
  }
  return res.status(204).end();
});
