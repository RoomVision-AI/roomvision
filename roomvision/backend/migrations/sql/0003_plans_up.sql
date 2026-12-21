-- RoomVision AI, migration 0003: plans, checklist, planner log, renders
-- Part of schema v1 (see docs/schema_v1.sql for the whole thing).

-- -------------------------------------------------------------------------------------
-- 3. PLANS: what the planner proposes, and the shopping checklist
-- -------------------------------------------------------------------------------------

CREATE TABLE plans (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id       uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    room_id          uuid NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    version          integer NOT NULL DEFAULT 1,
    created_by       text NOT NULL CHECK (created_by IN ('planner', 'user')),
    status           text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'final')),
    budget_amd       integer,                           -- the budget at the time of planning
    total_amd        integer NOT NULL DEFAULT 0,
    assumptions      jsonb NOT NULL DEFAULT '[]'::jsonb, -- e.g. ["2 coats", "10 percent waste"]
    summary          text,                              -- the plan's explanation (D3)
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (room_id, version)
);

-- One line per product in a plan = the shopping checklist (E4).
-- The price used is copied in, so a plan does not change when prices change later.
CREATE TABLE plan_items (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id          uuid NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    product_id       uuid NOT NULL REFERENCES products(id),
    price_id         uuid NOT NULL REFERENCES product_prices(id),  -- the observation used
    target           text NOT NULL CHECK (target IN ('wall', 'floor', 'furniture')),
    quantity         numeric(10,3) NOT NULL CHECK (quantity > 0),  -- 1 sofa, 3 cans, 12 packs
    unit_price_amd   integer NOT NULL CHECK (unit_price_amd > 0),
    line_total_amd   integer NOT NULL CHECK (line_total_amd >= 0),
    placement        jsonb,                             -- furniture: {x, y, flip, image_id}
    reason           text,                              -- why it was chosen (D3)
    is_purchased     boolean NOT NULL DEFAULT false,
    purchased_at     timestamptz
);

-- The planner's steps, logged so every recommendation can be traced (E3).
CREATE TABLE plan_steps (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id      uuid NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    step_no      smallint NOT NULL,
    tool         text NOT NULL,                         -- 'segment', 'rules', 'cost', 'optimize', 'render'
    input        jsonb NOT NULL DEFAULT '{}'::jsonb,
    output       jsonb NOT NULL DEFAULT '{}'::jsonb,
    duration_ms  integer,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (plan_id, step_no)
);

CREATE TABLE renders (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id         uuid NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    room_photo_id   uuid NOT NULL REFERENCES room_photos(id) ON DELETE CASCADE,
    track           text NOT NULL CHECK (track IN ('A', 'B')),   -- deterministic / diffusion
    storage_path    text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);


-- Supabase exposes tables in the public schema through its web API. Our app only talks
-- to the database through our own FastAPI backend, so we switch on Row Level Security
-- with no policies: the public API sees nothing, while our backend (the table owner)
-- is not affected. Per-user policies come in a later migration together with auth.
ALTER TABLE plans ENABLE ROW LEVEL SECURITY;
ALTER TABLE plan_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE plan_steps ENABLE ROW LEVEL SECURITY;
ALTER TABLE renders ENABLE ROW LEVEL SECURITY;
