-- RoomVision AI, migration 0001: catalog (stores, products, prices, images)
-- Part of schema v1 (see docs/schema_v1.sql for the whole thing).

-- Keep updated_at correct automatically.
CREATE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;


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

-- Latest known price per product.
-- security_invoker: the view obeys the same access rules as the table under it
CREATE VIEW product_current_price WITH (security_invoker = true) AS
SELECT DISTINCT ON (product_id)
       product_id, id AS price_id, price_amd, regular_price_amd, promo_until, observed_at
FROM product_prices
ORDER BY product_id, observed_at DESC;

CREATE TRIGGER products_updated_at BEFORE UPDATE ON products
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Supabase exposes tables in the public schema through its web API. Our app only talks
-- to the database through our own FastAPI backend, so we switch on Row Level Security
-- with no policies: the public API sees nothing, while our backend (the table owner)
-- is not affected. Per-user policies come in a later migration together with auth.
ALTER TABLE retailers ENABLE ROW LEVEL SECURITY;
ALTER TABLE import_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE products ENABLE ROW LEVEL SECURITY;
ALTER TABLE product_styles ENABLE ROW LEVEL SECURITY;
ALTER TABLE product_prices ENABLE ROW LEVEL SECURITY;
ALTER TABLE product_images ENABLE ROW LEVEL SECURITY;
