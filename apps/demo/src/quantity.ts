/**
 * Benchmark v3 (run 10, C1/B5 in docs/DEEP_REVIEW_RUN9.md): the quantity input says 1 to 10, so
 * Add to cart refuses anything else (999999, 1.5, 0) and the cart holds at most 10 of one
 * product. Not a planted bug: the same in both builds.
 */
export const MAX_PER_PRODUCT = 10;

/** The typed quantity as a whole number from 1 to 10, or null. */
export function parseQuantity(text: string): number | null {
  const trimmed = text.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const value = Number(trimmed);
  return value >= 1 && value <= MAX_PER_PRODUCT ? value : null;
}

/** How many more of a product fit in the cart, given how many are already there. */
export function roomFor(inCart: number): number {
  return Math.max(0, MAX_PER_PRODUCT - inCart);
}
