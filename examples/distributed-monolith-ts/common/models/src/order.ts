import { CardDetails, PaymentStatus } from "./payment";

export type OrderStatus = "PENDING" | "RESERVED" | "PAID" | "SHIPPED" | "CANCELLED";

export interface Address {
  name: string;
  street: string;
  postcode: string;
  city: string;
  country: string;
}

export interface OrderLine {
  sku: string;
  quantity: number;
  unitPriceCents: number;
}

export interface Order {
  id: string;
  customerId: string;
  customerEmail: string;
  shippingAddress: Address;
  lines: OrderLine[];
  status: OrderStatus;
  totalCents: number;
  reservationId?: string;
  paymentId?: string;
  paymentStatus?: PaymentStatus;
  warehouseBin?: string;
  createdAt: string;
}

export interface PlaceOrderRequest {
  customerEmail: string;
  shippingAddress: Address;
  lines: Array<{ sku: string; quantity: number }>;
  card: CardDetails;
}
