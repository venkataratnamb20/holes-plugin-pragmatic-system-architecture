import { OrderLine } from "@fernleaf/models";

export const FREE_SHIPPING_FROM_CENTS = 6000;
export const SHIPPING_CENTS = 595;

export function priceLines(
  requested: Array<{ sku: string; quantity: number }>,
  prices: Map<string, number>,
): OrderLine[] {
  return requested.map(({ sku, quantity }) => {
    const unitPriceCents = prices.get(sku);
    if (unitPriceCents === undefined) {
      throw new Error(`unknown sku ${sku}`);
    }
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > 50) {
      throw new Error(`invalid quantity ${quantity} for ${sku}`);
    }
    return { sku, quantity, unitPriceCents };
  });
}

export function computeTotal(lines: OrderLine[]): number {
  const subtotal = lines.reduce((sum, l) => sum + l.unitPriceCents * l.quantity, 0);
  return subtotal >= FREE_SHIPPING_FROM_CENTS ? subtotal : subtotal + SHIPPING_CENTS;
}
