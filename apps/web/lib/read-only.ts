/**
 * A5: read-only mode ("live site: never send data"). The worker's summary lists each send it
 * refused, once, with the first page it was refused on.
 */

export type RefusedSend = { request: string; page: string };

/** The refused sends in a run's summary; anything malformed is left out. */
export function refusedSends(summary: Record<string, unknown> | null): RefusedSend[] {
  const raw = summary?.read_only_blocked;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (item): item is RefusedSend =>
      typeof item === "object" && item !== null && typeof item.request === "string" && typeof item.page === "string",
  );
}
