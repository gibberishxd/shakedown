import { describe, expect, it } from "vitest";
import { isDemoTarget, parseRunInput, sameOrigin } from "./targets";

describe("parseRunInput", () => {
  it("accepts a public URL in passive mode", () => {
    const result = parseRunInput({ targetUrl: " https://example.com ", mode: "passive", focus: "" });
    expect(result).toEqual({
      ok: true,
      value: { targetUrl: "https://example.com/", mode: "passive", focus: null, engine: "loop", engineModel: null, readOnly: false },
    });
  });

  it("rejects non-http schemes", () => {
    const result = parseRunInput({ targetUrl: "file:///etc/passwd", mode: "passive" });
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.errors.targetUrl).toMatch(/http/);
  });

  it.each([
    ["example.com", "https://example.com/"],
    ["www.example.com/shop?page=2", "https://www.example.com/shop?page=2"],
    ["example.com:8443", "https://example.com:8443/"],
    ["localhost:5173", "http://localhost:5173/"],
    ["127.0.0.1:5173/cart", "http://127.0.0.1:5173/cart"],
    ["http://example.com", "http://example.com/"],
  ])("reads %s as %s", (typed, targetUrl) => {
    expect(parseRunInput({ targetUrl: typed, mode: "passive" })).toMatchObject({ ok: true, value: { targetUrl } });
  });

  it("matches an address typed without https:// to a verified domain", () => {
    const result = parseRunInput({ targetUrl: "example.com", mode: "interactive" }, ["https://example.com"]);
    expect(result.ok).toBe(true);
  });

  it.each(["hello", "not a url", "https//example.com", "mailto:me@example.com", "javascript:alert(1)", "me@example.com", "ftp://example.com"])(
    "still refuses %s",
    (typed) => {
      expect(parseRunInput({ targetUrl: typed, mode: "passive" })).toMatchObject({ ok: false, errors: { targetUrl: expect.any(String) } });
    },
  );

  it("rejects an empty URL with a helpful message", () => {
    const result = parseRunInput({ targetUrl: "", mode: "passive" });
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.errors.targetUrl).toBe("Enter the URL of the app to test.");
  });

  it("allows interactive mode on the demo shop", () => {
    expect(parseRunInput({ targetUrl: "http://localhost:5173/", mode: "interactive" }).ok).toBe(true);
  });

  it("refuses interactive mode on an unverified domain", () => {
    const result = parseRunInput({ targetUrl: "https://example.com", mode: "interactive" });
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.errors.mode).toMatch(/verified.*Settings → Domains/);
  });

  it("allows interactive mode on a verified domain", () => {
    const result = parseRunInput({ targetUrl: "https://example.com/app", mode: "interactive" }, [
      "https://example.com",
    ]);
    expect(result.ok).toBe(true);
  });

  it("limits the focus length", () => {
    const result = parseRunInput({
      targetUrl: "https://a.test",
      mode: "passive",
      focus: "x".repeat(301),
    });
    expect(result.ok).toBe(false);
  });
});

describe("origins", () => {
  it("compares scheme, host and port", () => {
    expect(sameOrigin("http://localhost:5173/cart", "http://localhost:5173")).toBe(true);
    expect(sameOrigin("http://localhost:5174", "http://localhost:5173")).toBe(false);
  });

  it("knows both demo shops", () => {
    expect(isDemoTarget("http://localhost:5173/products/1")).toBe(true);
    expect(isDemoTarget("http://localhost:5174/")).toBe(true);
    expect(isDemoTarget("https://example.com")).toBe(false);
  });
});

describe("parseRunInput: deep mode (run 9)", () => {
  it("is an interactive run with the deep engine, on the demo shop", () => {
    const result = parseRunInput({ targetUrl: "http://localhost:5173/", mode: "deep" });
    expect(result).toEqual({
      ok: true,
      value: { targetUrl: "http://localhost:5173/", mode: "interactive", focus: null, engine: "deep", engineModel: null, readOnly: false },
    });
  });

  it("follows the interactive rule: demo shop or a verified domain only", () => {
    expect(parseRunInput({ targetUrl: "https://example.com", mode: "deep" })).toMatchObject({ ok: false, errors: { mode: expect.any(String) } });
    expect(parseRunInput({ targetUrl: "https://example.com", mode: "deep" }, ["https://example.com"])).toMatchObject({ ok: true });
  });

  it("takes Sonnet 5.5 or Opus 5.5, nothing else", () => {
    const opus = parseRunInput({ targetUrl: "http://localhost:5173/", mode: "deep", engineModel: "claude-opus-5-5" });
    expect(opus).toMatchObject({ ok: true, value: { engineModel: "claude-opus-5-5" } });
    const other = parseRunInput({ targetUrl: "http://localhost:5173/", mode: "deep", engineModel: "claude-haiku-5-5" });
    expect(other).toMatchObject({ ok: false, errors: { engineModel: expect.any(String) } });
  });

  it("leaves the current loop as it was", () => {
    const loop = parseRunInput({ targetUrl: "http://localhost:5173/", mode: "interactive", engineModel: "claude-opus-5-5" });
    expect(loop).toMatchObject({ ok: true, value: { mode: "interactive", engine: "loop", engineModel: null } });
  });

  it("takes read-only mode, a live site that must never receive data (A5)", () => {
    for (const mode of ["interactive", "deep", "passive"]) {
      const result = parseRunInput({ targetUrl: "http://localhost:5173/", mode, readOnly: true });
      expect(result).toMatchObject({ ok: true, value: { readOnly: true } });
    }
    expect(parseRunInput({ targetUrl: "http://localhost:5173/", mode: "deep" })).toMatchObject({ ok: true, value: { readOnly: false } });
    const wrong = parseRunInput({ targetUrl: "http://localhost:5173/", mode: "deep", readOnly: "yes" });
    expect(wrong).toMatchObject({ ok: false, errors: { readOnly: expect.any(String) } });
  });
});
