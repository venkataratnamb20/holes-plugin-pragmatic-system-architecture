import { describe, expect, it } from "vitest";
import { allocate, OutOfStock } from "../src/allocation";

const levels = [
  { sku: "MONSTERA-30", stock: 10, reserved: 7 },
  { sku: "OLIVE-120", stock: 2, reserved: 0 },
];

describe("allocate", () => {
  it("adds requested quantities to the reserved counts", () => {
    const result = allocate(levels, [
      { sku: "MONSTERA-30", quantity: 2 },
      { sku: "OLIVE-120", quantity: 1 },
    ]);
    expect(Object.fromEntries(result)).toEqual({ "MONSTERA-30": 9, "OLIVE-120": 1 });
  });

  it("counts repeated lines for the same sku together", () => {
    expect(() =>
      allocate(levels, [
        { sku: "MONSTERA-30", quantity: 2 },
        { sku: "MONSTERA-30", quantity: 2 },
      ]),
    ).toThrow(OutOfStock);
  });

  it("rejects unknown skus", () => {
    expect(() => allocate(levels, [{ sku: "CACTUS-5", quantity: 1 }])).toThrow(OutOfStock);
  });
});
