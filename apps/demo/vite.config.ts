import { existsSync } from "node:fs";
import { join } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig, type Connect, type Plugin } from "vite";
import { profileOrders } from "./src/orderData";

/**
 * Two builds from one codebase:
 *   vite              → buggy shop on 5173 (mode "development")
 *   vite --mode clean → clean shop on 5174, every planted bug switched off (see src/bugs.ts)
 */
export default defineConfig(({ mode }) => {
  const clean = mode === "clean";
  return {
    plugins: [react(), demoApi(clean)],
    // host.docker.internal: the local production stack's workers reach the demo from Docker
    // (docs/DEPLOY.md); Vite otherwise refuses unknown Host headers.
    server: { port: clean ? 5174 : 5173, strictPort: true, allowedHosts: ["host.docker.internal"] },
    preview: { port: clean ? 5174 : 5173, strictPort: true },
  };
});


/** About 150 KB of rates: 40 currency pairs, each with 500 five-minute points (deterministic). */
function rates(internal: boolean) {
  const codes = ["EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "SEK", "NOK", "DKK"];
  const pairs = codes.flatMap((a) => ["USD", "EUR", "GBP", "JPY"].filter((b) => b !== a).map((b) => `${a}/${b}`)).slice(0, 40);
  return {
    base: "USD",
    updated: "2026-12-01T12:00:00Z",
    rates: pairs.map((pair, i) => ({
      pair,
      rate: Number((1 + i / 37).toFixed(4)),
      history: Array.from({ length: 500 }, (_, t) => Number((1 + i / 37 + Math.sin(t / 9) / 100).toFixed(5))),
      ...(internal ? { internal_margin: 0.012, commission_override: 0.004 } : {}),
    })),
  };
}

// Benchmark v5 (A7, D145): a hashed script both builds load, as a production build's bundle is.
const STATIC_BUNDLE = "/static/js/main.3f9a1c2b.js";
const ASSET = /\.(?:js|mjs|css|map|png|jpe?g|gif|svg|webp|ico|woff2?|ttf|json)$/i;

/** A tiny fake backend inside the dev server, so the shop has real HTTP responses to test. */
function demoApi(clean: boolean): Plugin {
  const root = process.cwd();
  const onDisk = (path: string) =>
    [root, join(root, "public"), join(root, "dist")].some((dir) => existsSync(join(dir, decodeURIComponent(path))));
  const handler: Connect.NextHandleFunction = (req, res, next) => {
    const path = (req.url ?? "").split("?")[0];

    if (path === STATIC_BUNDLE) {
      res.setHeader("Content-Type", "text/javascript");
      res.setHeader("Cache-Control", "public, max-age=31536000, immutable");
      res.end('window.shopBuild = "3f9a1c2b";\n');
      return;
    }

    if (clean && ASSET.test(path) && !path.startsWith("/@") && !onDisk(path)) {
      // A missing file is a 404, never the app's HTML (bug 16's fix).
      res.statusCode = 404;
      res.setHeader("Content-Type", "text/plain");
      res.end("Not found");
      return;
    }

    if (!clean && !ASSET.test(path) && !path.startsWith("/@") && !path.startsWith("/api/")) {
      // Bug 16: the HTML pages go out without Cache-Control, so browsers may keep an old copy
      // whose hashed scripts a deploy removed; and a missing /static/ file gets the app's HTML
      // (the dev server's fallback) instead of a 404, so that old page loads blank.
      const setHeader = res.setHeader.bind(res);
      res.setHeader = (name: string, value: number | string | readonly string[]) =>
        name.toLowerCase() === "cache-control" ? res : setHeader(name, value);
    }

    if (path === "/api/profile") {
      res.setHeader("Content-Type", "application/json");
      if (!clean) {
        // Bug 2: the profile API fails with a server error.
        res.statusCode = 500;
        res.end(JSON.stringify({ error: "Internal Server Error" }));
        return;
      }
      res.end(JSON.stringify({ orders: profileOrders() }));
      return;
    }

    if (path === "/api/rates") {
      // Benchmark v5 (A3): exchange rates with a day of history per pair, about 150 KB. Bug 19:
      // the buggy build's public answer carries internal pricing fields.
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify(rates(!clean)));
      return;
    }

    if (path === "/api/notifications") {
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ unread: 2, items: [{ id: 1, text: "New mugs are in" }, { id: 2, text: "Free returns this month" }] }));
      return;
    }

    if (path === "/api/health") {
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ ok: true }));
      return;
    }

    if (path === "/return-policy") {
      // Bug 3's target: an old URL that no longer exists. Only the buggy footer links here.
      res.statusCode = 404;
      res.setHeader("Content-Type", "text/html");
      res.end('<!doctype html><html lang="en"><title>404 Not Found</title><h1>404 Not Found</h1></html>');
      return;
    }

    next();
  };

  return {
    name: "demo-api",
    configureServer: (server) => void server.middlewares.use(handler),
    configurePreviewServer: (server) => void server.middlewares.use(handler),
  };
}
