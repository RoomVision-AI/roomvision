-- =====================================================================================
-- RoomVision AI - database schema v1 (PostgreSQL 15+, Supabase)
--
-- Conventions
--   * ids are UUIDs (safe to show in URLs, can be created on the phone or the server)
--   * money is whole Armenian drams in INTEGER columns named *_amd (no floats for money)
--   * lengths are centimetres in NUMERIC(7,1) columns named *_cm
--   * every table has created_at; tables whose rows change also have updated_at
--   * fixed lists of values use TEXT + CHECK instead of Postgres ENUM types,
--     because adding a value to a CHECK is a one-line migration
--   * user accounts live in Supabase Auth (auth.users); our tables keep the user's id
--     in owner_id. The foreign key to auth.users is added only on Supabase (see the end),
--     so this file also runs on a plain local Postgres.
-- =====================================================================================

-- -------------------------------------------------------------------------------------
-- 1. CATALOG: where products come from
-- -------------------------------------------------------------------------------------

CREATE TABLE retailers (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name              text NOT NULL UNIQUE,              -- 'Vega', 'Domus', 'Ashley HomeStore Armenia'
    website_url       text NOT NULL,
    -- what we are allowed to do with their data (see the plan's product-data rules)
    data_permission   text NOT NULL DEFAULT 'none'
                      CHECK (data_permission IN ('none', 'requested', 'granted', 'refused')),
    permission_notes  text,
    created_at        timestamptz NOT NULL DEFAULT now()
);

-- One row per run of an importer (scraper, CSV upload, API). Every price and image
-- points back to the run that brought it in: that is our data provenance.
CREATE TABLE import_runs (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    retailer_id    uuid NOT NULL REFERENCES retailers(id),
    source_type    text NOT NULL CHECK (source_type IN ('scrape', 'csv', 'api', 'manual')),
    status         text NOT NULL DEFAULT 'running'
                   CHECK (status IN ('running', 'succeeded', 'failed')),
    started_at     timestamptz NOT NULL DEFAULT now(),
    finished_at    timestamptz,
    items_seen     integer NOT NULL DEFAULT 0,
    items_new      integer NOT NULL DEFAULT 0,
    items_changed  integer NOT NULL DEFAULT 0,
    error          text
);

-- Small tree of categories: furniture > sofa, furniture > armchair, finishes > paint ...
CREATE TABLE categories (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug       text NOT NULL UNIQUE,                    -- 'sofa', 'armchair', 'paint'
    name       text NOT NULL,
    parent_id  uuid REFERENCES categories(id),
    -- how the product is used: placed in the room, or applied to a surface
    kind       text NOT NULL CHECK (kind IN ('furniture', 'surface_finish', 'group'))
);

CREATE TABLE products (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    retailer_id        uuid NOT NULL REFERENCES retailers(id),
    external_id        text NOT NULL,                   -- the store's own SKU / product code
    category_id        uuid NOT NULL REFERENCES categories(id),
    name               text NOT NULL,
    brand              text,
    description        text,
    product_url        text NOT NULL,
    color_name         text,                            -- as the store writes it: 'dark grey'
    color_hex          char(7) CHECK (color_hex ~ '^#[0-9A-Fa-f]{6}$'),  -- measured by us
    material           text,

    -- Furniture: outer dimensions, as listed by the store
    width_cm           numeric(7,1) CHECK (width_cm  > 0),
    depth_cm           numeric(7,1) CHECK (depth_cm  > 0),
    height_cm          numeric(7,1) CHECK (height_cm > 0),
    seat_height_cm     numeric(7,1) CHECK (seat_height_cm > 0),
    -- where the dimensions came from; estimated ones are always shown as "about"
    dimensions_source  text CHECK (dimensions_source IN (
                           'spec_table', 'description_text', 'manual',            -- from the store / us
                           'estimated_same_line', 'estimated_category_default',   -- estimates (F-16)
                           'estimated_from_image')),
    dimensions_uncertainty_cm numeric(6,1) CHECK (dimensions_uncertainty_cm >= 0), -- +/- ; null = as listed

    -- Surface finishes (paint, laminate): what one sale unit contains and covers
    sale_unit          text NOT NULL DEFAULT 'piece'
                       CHECK (sale_unit IN ('piece', 'can', 'pack', 'roll')),
    unit_quantity      numeric(10,3) CHECK (unit_quantity > 0),       -- e.g. 2.5 (litres) or 2.13 (m2)
    unit_quantity_unit text CHECK (unit_quantity_unit IN ('l', 'm2', 'piece')),
    coverage_m2_per_l  numeric(6,2) CHECK (coverage_m2_per_l > 0),    -- paint only

    -- Knowledge-engineering annotations (filled by us, not by the store)
    tone               text CHECK (tone IN ('light', 'medium', 'dark')),

    specs              jsonb NOT NULL DEFAULT '{}'::jsonb,  -- everything else from the spec table
    availability       text NOT NULL DEFAULT 'unknown'
                       CHECK (availability IN ('in_stock', 'out_of_stock', 'unknown')),
    is_active          boolean NOT NULL DEFAULT true,       -- false = gone from the store
    first_seen_at      timestamptz NOT NULL DEFAULT now(),
    last_seen_at       timestamptz NOT NULL DEFAULT now(),
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),

    UNIQUE (retailer_id, external_id),
    -- paint needs coverage; anything sold in cans/packs needs its quantity
    CHECK (sale_unit = 'piece' OR (unit_quantity IS NOT NULL AND unit_quantity_unit IS NOT NULL))
);
CREATE INDEX products_category_idx ON products (category_id) WHERE is_active;

-- Style labels, e.g. (sofa X, 'scandinavian'). The style codes are the individuals
-- of the DesignStyle class in the OWL ontology; the rules themselves live in code.
-- One row per (product, style, source): a model guess and a manual label can both exist,
-- so we can measure how often CLIP agrees with us (F-26, F-38).
-- Which label wins is decided in code: manual > store > rule > model.
CREATE TABLE product_styles (
    product_id     uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    style_code     text NOT NULL,                       -- 'modern', 'minimalist', 'scandinavian'
    source         text NOT NULL DEFAULT 'manual'
                   CHECK (source IN ('store', 'rule', 'model', 'manual')),
    confidence     numeric(4,3) CHECK (confidence BETWEEN 0 AND 1),  -- rule/model only
    model_version  text,                                -- e.g. 'clip-vit-b32-onnx-1'
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (product_id, style_code, source),
    CHECK (source <> 'model' OR (confidence IS NOT NULL AND model_version IS NOT NULL))
);

-- Price observations. The current price is simply the latest row (see the view below),
-- so price history comes for free.
CREATE TABLE product_prices (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id         uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    price_amd          integer NOT NULL CHECK (price_amd > 0),        -- what the customer pays now
    regular_price_amd  integer CHECK (regular_price_amd > 0),         -- before a sale, if any
    promo_until        date,
    observed_at        timestamptz NOT NULL DEFAULT now(),
    import_run_id      uuid REFERENCES import_runs(id)
);
CREATE INDEX product_prices_latest_idx ON product_prices (product_id, observed_at DESC);

-- Every photo a store shows for a product. The viewpoint fields let the renderer pick
-- the photo whose angle best matches the user's room.
CREATE TABLE product_images (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id         uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    source_url         text NOT NULL,                   -- the store's image address
    storage_path       text,                            -- our private cached copy
    cutout_path        text,                            -- background removed (furniture)
    position           smallint NOT NULL DEFAULT 0,     -- order in the store's gallery
    view_type          text NOT NULL DEFAULT 'unknown'
                       CHECK (view_type IN ('product_white_bg', 'room_scene', 'detail',
                                            'dimensions_sheet', 'swatch', 'unknown')),
    camera_yaw_deg     numeric(5,1),                    -- 0 = straight front view
    camera_pitch_deg   numeric(5,1),                    -- how far the photo looks down
    width_px           integer,
    height_px          integer,
    import_run_id      uuid REFERENCES import_runs(id),
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (product_id, source_url)
);

-- -------------------------------------------------------------------------------------
-- 2. USER PROJECTS
-- -------------------------------------------------------------------------------------

CREATE TABLE projects (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id         uuid NOT NULL,                     -- auth.users.id (Supabase)
    name             text NOT NULL,
    budget_amd       integer CHECK (budget_amd > 0),
    style_code       text,                              -- chosen style
    preferred_colors jsonb NOT NULL DEFAULT '[]'::jsonb, -- e.g. ["#F2EFE9", "light oak"]
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX projects_owner_idx ON projects (owner_id);

CREATE TABLE rooms (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    room_type   text NOT NULL DEFAULT 'living_room'
                CHECK (room_type IN ('living_room', 'bedroom', 'other')),
    length_cm   numeric(7,1) CHECK (length_cm > 0),
    width_cm    numeric(7,1) CHECK (width_cm  > 0),
    height_cm   numeric(7,1) CHECK (height_cm > 0),
    -- where the numbers came from (F-15, F-17). Floor size and ceiling height are often
    -- known differently (the user measures the floor, the ceiling is a default), so each
    -- has its own source and +/- uncertainty. Fit checks use value + uncertainty (F-18).
    floor_size_source       text CHECK (floor_size_source IN ('user', 'photo_estimate', 'default')),
    floor_size_uncertainty_cm numeric(6,1) CHECK (floor_size_uncertainty_cm >= 0),
    height_source           text CHECK (height_source IN ('user', 'photo_estimate', 'default')),
    height_uncertainty_cm   numeric(6,1) CHECK (height_uncertainty_cm >= 0),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- A photo of a room, plus the camera geometry we work out for it
-- (the same numbers as RoomCamera in experiments/placement_test).
CREATE TABLE room_photos (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id          uuid NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    storage_path     text NOT NULL,
    width_px         integer NOT NULL CHECK (width_px  > 0),
    height_px        integer NOT NULL CHECK (height_px > 0),
    floor_corners    jsonb,                             -- 4 tapped points [[x,y], ...]
    horizon_y        numeric(8,2),
    camera_height_m  numeric(5,3),
    focal_px         numeric(8,2),
    -- how the geometry above was obtained (F-15, F-17)
    focal_source     text CHECK (focal_source IN ('exif', 'estimated', 'default')),
    calibration_method text CHECK (calibration_method IN
                         ('floor_corners', 'reference_object', 'depth_model', 'default')),
    reference_object jsonb,                             -- e.g. {"type":"door","height_cm":200,"user_confirmed":true}
    calibration_confidence numeric(4,3) CHECK (calibration_confidence BETWEEN 0 AND 1),
    created_at       timestamptz NOT NULL DEFAULT now()
);

-- One mask per detected region. A user correction is stored as a new row with
-- source = 'user', so the model's original output is kept for evaluation.
CREATE TABLE segmentation_masks (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_photo_id   uuid NOT NULL REFERENCES room_photos(id) ON DELETE CASCADE,
    label           text NOT NULL
                    CHECK (label IN ('wall', 'floor', 'ceiling', 'window', 'door',
                                     'sofa', 'armchair', 'bed', 'table', 'cabinet',
                                     'other_furniture', 'other')),
    storage_path    text NOT NULL,                      -- PNG mask
    source          text NOT NULL CHECK (source IN ('model', 'user')),
    model_version   text,                               -- e.g. 'segformer-b2-ade-onnx-1'
    keep            boolean NOT NULL DEFAULT false,     -- user wants this furniture kept
    created_at      timestamptz NOT NULL DEFAULT now()
);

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

-- -------------------------------------------------------------------------------------
-- 5. CONVENIENCE
-- -------------------------------------------------------------------------------------

-- Latest known price per product.
-- security_invoker: the view obeys the same access rules as the table under it
CREATE VIEW product_current_price WITH (security_invoker = true) AS
SELECT DISTINCT ON (product_id)
       product_id, id AS price_id, price_amd, regular_price_amd, promo_until, observed_at
FROM product_prices
ORDER BY product_id, observed_at DESC;

-- Keep updated_at correct automatically.
CREATE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

CREATE TRIGGER products_updated_at BEFORE UPDATE ON products
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER projects_updated_at BEFORE UPDATE ON projects
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER rooms_updated_at BEFORE UPDATE ON rooms
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Block Supabase's public web API (see the migrations for the explanation).
ALTER TABLE retailers ENABLE ROW LEVEL SECURITY;
ALTER TABLE import_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE products ENABLE ROW LEVEL SECURITY;
ALTER TABLE product_styles ENABLE ROW LEVEL SECURITY;
ALTER TABLE product_prices ENABLE ROW LEVEL SECURITY;
ALTER TABLE product_images ENABLE ROW LEVEL SECURITY;
ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE rooms ENABLE ROW LEVEL SECURITY;
ALTER TABLE room_photos ENABLE ROW LEVEL SECURITY;
ALTER TABLE segmentation_masks ENABLE ROW LEVEL SECURITY;
ALTER TABLE plans ENABLE ROW LEVEL SECURITY;
ALTER TABLE plan_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE plan_steps ENABLE ROW LEVEL SECURITY;
ALTER TABLE renders ENABLE ROW LEVEL SECURITY;
ALTER TABLE jobs ENABLE ROW LEVEL SECURITY;

-- -------------------------------------------------------------------------------------
-- 6. SUPABASE ONLY (run separately there; not part of the portable migration)
-- -------------------------------------------------------------------------------------
-- ALTER TABLE projects ADD CONSTRAINT projects_owner_fk
--     FOREIGN KEY (owner_id) REFERENCES auth.users(id) ON DELETE CASCADE;
-- Row Level Security so a user only ever sees their own projects is added in a later
-- migration, together with the API's auth.
