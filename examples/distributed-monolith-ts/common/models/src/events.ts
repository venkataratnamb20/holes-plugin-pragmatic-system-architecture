export const EXCHANGE = "fernleaf.events";

export interface OrderPlacedEvent {
  type: "order.placed";
  orderId: string;
  customerEmail: string;
  totalCents: number;
  reservationId: string;
}

export interface OrderCancelledEvent {
  type: "order.cancelled";
  orderId: string;
  reservationId: string;
  paymentId?: string;
}

export type FernleafEvent = OrderPlacedEvent | OrderCancelledEvent;
