import { describe, expect, it } from "vitest";
import { matchesSearch } from "./search";

describe("matchesSearch (v3, R1)", () => {
  it("ignores case and spaces around the query", () => {
    expect(matchesSearch("Desk Lamp", "lamp ")).toBe(true);
    expect(matchesSearch("Desk Lamp", "  LAMP")).toBe(true);
  });

  it("matches everything for an empty query", () => {
    expect(matchesSearch("Desk Lamp", "   ")).toBe(true);
  });

  it("doesn't match other names", () => {
    expect(matchesSearch("Desk Lamp", "mug")).toBe(false);
  });
});
