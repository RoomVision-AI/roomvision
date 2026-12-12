-- RoomVision AI, migration 0002: user projects (projects, rooms, photos, masks)
-- Part of schema v1 (see docs/schema_v1.sql for the whole thing).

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

CREATE TRIGGER projects_updated_at BEFORE UPDATE ON projects
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER rooms_updated_at BEFORE UPDATE ON rooms
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Supabase exposes tables in the public schema through its web API. Our app only talks
-- to the database through our own FastAPI backend, so we switch on Row Level Security
-- with no policies: the public API sees nothing, while our backend (the table owner)
-- is not affected. Per-user policies come in a later migration together with auth.
ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE rooms ENABLE ROW LEVEL SECURITY;
ALTER TABLE room_photos ENABLE ROW LEVEL SECURITY;
ALTER TABLE segmentation_masks ENABLE ROW LEVEL SECURITY;
