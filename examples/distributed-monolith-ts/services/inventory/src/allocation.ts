export interface StockLevel {
  sku: string;
  stock: number;
  reserved: number;
}

export class OutOfStock extends Error {
  constructor(public readonly sku: string) {
    super(`not enough stock for ${sku}`);
  }
}

/** Returns the new reserved counts, or throws if any line cannot be served. */
export function allocate(
  levels: StockLevel[],
  requested: Array<{ sku: string; quantity: number }>,
): Map<string, number> {
  const bySku = new Map(levels.map((l) => [l.sku, l]));
  const reserved = new Map<string, number>();
  for (const { sku, quantity } of requested) {
    const level = bySku.get(sku);
    const already = reserved.get(sku) ?? level?.reserved ?? 0;
    if (!level || level.stock - already < quantity) {
      throw new OutOfStock(sku);
    }
    reserved.set(sku, already + quantity);
  }
  return reserved;
}
