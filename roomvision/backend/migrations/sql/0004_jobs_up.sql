-- RoomVision AI, migration 0004: background job queue
-- Part of schema v1 (see docs/schema_v1.sql for the whole thing).

-- -------------------------------------------------------------------------------------
-- 4. BACKGROUND JOBS: slow work (segmentation, rendering, imports) for the worker
-- -------------------------------------------------------------------------------------
-- The worker takes the oldest queued job with:
--   SELECT ... FROM jobs WHERE status = 'queued' ORDER BY created_at
--   FOR UPDATE SKIP LOCKED LIMIT 1;
-- so several workers never take the same job.

CREATE TABLE jobs (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    type         text NOT NULL CHECK (type IN ('segment', 'render', 'plan', 'import')),
    status       text NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    payload      jsonb NOT NULL DEFAULT '{}'::jsonb,
    result       jsonb,
    error        text,
    attempts     smallint NOT NULL DEFAULT 0,
    owner_id     uuid,                                  -- who asked for it (null for imports)
    created_at   timestamptz NOT NULL DEFAULT now(),
    started_at   timestamptz,
    finished_at  timestamptz
);
CREATE INDEX jobs_queue_idx ON jobs (created_at) WHERE status = 'queued';


-- Supabase exposes tables in the public schema through its web API. Our app only talks
-- to the database through our own FastAPI backend, so we switch on Row Level Security
-- with no policies: the public API sees nothing, while our backend (the table owner)
-- is not affected. Per-user policies come in a later migration together with auth.
ALTER TABLE jobs ENABLE ROW LEVEL SECURITY;
