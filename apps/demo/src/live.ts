import { useEffect, useState } from "react";
import { bug } from "./bugs";

/**
 * Benchmark v5 (A3): live bits in the footer.
 * - Store updates: three small parts of the page show them. Bug 18: each part fetches its own
 *   copy, so /api/notifications is requested three times per page load (six with React's
 *   development double effects); the clean build shares one request.
 * - Exchange rates (about 150 KB): fetched once. Bug 17: the buggy build fetches them again every
 *   15 seconds while the page is open, with nobody doing anything.
 * - A health check every 15 seconds in both builds: a tiny poll, not a bug.
 */
export const POLL_MS = 15_000;

type Updates = { unread: number; items: { id: number; text: string }[] };
let shared: Promise<Updates> | null = null;

function loadUpdates(): Promise<Updates> {
  if (bug(18) || !shared) shared = fetch("/api/notifications").then((r) => r.json());
  return shared;
}

export function useUpdates(): Updates | null {
  const [updates, setUpdates] = useState<Updates | null>(null);
  useEffect(() => {
    let live = true;
    loadUpdates().then((u) => live && setUpdates(u), () => undefined);
    return () => {
      live = false;
    };
  }, []);
  return updates;
}

type Rates = { base: string; updated: string };

export function useRates(): Rates | null {
  const [rates, setRates] = useState<Rates | null>(null);
  useEffect(() => {
    let live = true;
    const load = () =>
      fetch("/api/rates")
        .then((r) => r.json())
        .then((r: Rates) => live && setRates({ base: r.base, updated: r.updated }), () => undefined);
    load();
    const health = window.setInterval(() => void fetch("/api/health").catch(() => undefined), POLL_MS);
    const poll = bug(17) ? window.setInterval(load, POLL_MS) : undefined;
    return () => {
      live = false;
      window.clearInterval(health);
      if (poll !== undefined) window.clearInterval(poll);
    };
  }, []);
  return rates;
}
