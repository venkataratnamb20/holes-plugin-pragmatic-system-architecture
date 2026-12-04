import { describe, expect, it } from "vitest";
import { computeTotal, priceLines, SHIPPING_CENTS } from "../src/pricing";

const prices = new Map([
  ["MONSTERA-30", 2490],
  ["FICUS-LYRATA-60", 4990],
]);

describe("priceLines", () => {
  it("uses catalogue prices", () => {
    expect(priceLines([{ sku: "MONSTERA-30", quantity: 2 }], prices)).toEqual([
      { sku: "MONSTERA-30", quantity: 2, unitPriceCents: 2490 },
    ]);
  });

  it("rejects unknown skus and silly quantities", () => {
    expect(() => priceLines([{ sku: "NOPE", quantity: 1 }], prices)).toThrow(/unknown sku/);
    expect(() => priceLines([{ sku: "MONSTERA-30", quantity: 0 }], prices)).toThrow(/invalid quantity/);
    expect(() => priceLines([{ sku: "MONSTERA-30", quantity: 1.5 }], prices)).toThrow(/invalid quantity/);
  });
});

describe("computeTotal", () => {
  it("adds shipping below the free-shipping threshold", () => {
    expect(computeTotal([{ sku: "MONSTERA-30", quantity: 1, unitPriceCents: 2490 }])).toBe(2490 + SHIPPING_CENTS);
  });

  it("ships for free from 60 euros", () => {
    expect(computeTotal([{ sku: "FICUS-LYRATA-60", quantity: 2, unitPriceCents: 4990 }])).toBe(9980);
  });
});
