export type CareLevel = "easy" | "moderate" | "expert";

export interface Product {
  sku: string;
  name: string;
  latinName: string;
  priceCents: number;
  stock: number;
  reserved: number;
  careLevel: CareLevel;
  potSizeCm: number;
  shipsInWinter: boolean;
}
