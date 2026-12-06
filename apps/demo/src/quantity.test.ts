import { describe, expect, it } from "vitest";
import { MAX_PER_PRODUCT, parseQuantity, roomFor } from "./quantity";

describe("parseQuantity (v3, C1)", () => {
  it("accepts whole numbers from 1 to 10", () => {
    expect(parseQuantity("1")).toBe(1);
    expect(parseQuantity(" 10 ")).toBe(10);
  });

  it("refuses anything else", () => {
    for (const text of ["0", "11", "999999", "1.5", "-2", "", "abc", "2e1"]) {
      expect(parseQuantity(text)).toBeNull();
    }
  });
});

describe("roomFor", () => {
  it("is what's left of the per-product limit", () => {
    expect(roomFor(0)).toBe(MAX_PER_PRODUCT);
    expect(roomFor(8)).toBe(2);
    expect(roomFor(12)).toBe(0);
  });
});
