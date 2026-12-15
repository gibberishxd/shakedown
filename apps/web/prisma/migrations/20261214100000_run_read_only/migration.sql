-- A5: read-only mode per run ("live site: never send data"). Every browser context of the run
-- refuses every method but GET/HEAD/OPTIONS, never connects a WebSocket and blocks service
-- workers; signing in is the one send allowed. What it refused is listed in the run's summary.

ALTER TABLE "runs" ADD COLUMN "read_only" BOOLEAN NOT NULL DEFAULT false;
