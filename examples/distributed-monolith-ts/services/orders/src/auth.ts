import { NextFunction, Request, Response } from "express";
import jwt from "jsonwebtoken";

const PUBLIC_KEY = process.env.AUTH_PUBLIC_KEY ?? "";

export interface CustomerRequest extends Request {
  customerId?: string;
}

/** Verifies the shop's customer JWT (RS256, issued by the auth service) and exposes its subject. */
export function requireCustomer(req: CustomerRequest, res: Response, next: NextFunction) {
  const header = req.header("authorization") ?? "";
  const token = header.startsWith("Bearer ") ? header.slice(7) : "";
  try {
    const claims = jwt.verify(token, PUBLIC_KEY, { algorithms: ["RS256"], audience: "fernleaf-shop" });
    req.customerId = String((claims as { sub: string }).sub);
    return next();
  } catch {
    return res.status(401).json({ error: "unauthorized" });
  }
}
