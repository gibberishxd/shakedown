import { describe, expect, it } from "vitest";
import { refusedSends } from "./read-only";

describe("refusedSends", () => {
  it("reads the sends read-only mode refused from a run's summary (A5)", () => {
    const summary = { read_only_blocked: [{ request: "POST https://app.test/api/save", page: "https://app.test/profile" }] };
    expect(refusedSends(summary)).toEqual([{ request: "POST https://app.test/api/save", page: "https://app.test/profile" }]);
  });

  it("is empty without a summary or a list, and leaves malformed entries out", () => {
    expect(refusedSends(null)).toEqual([]);
    expect(refusedSends({ pages: 3 })).toEqual([]);
    expect(refusedSends({ read_only_blocked: [{ request: 5 }, "POST /x", null] })).toEqual([]);
  });
});
