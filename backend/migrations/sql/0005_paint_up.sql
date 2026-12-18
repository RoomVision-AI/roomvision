-- RoomVision AI, migration 0005: wall paint layers (F-13).
-- Each tap with a colour is one layer: the wall area we found (a PNG mask) and the colour.
-- Layers are drawn in order, so "undo" = delete the newest one. product_id links a layer to
-- a store's paint once paint is in the catalog (nullable until then).

CREATE TABLE paint_layers (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_photo_id  uuid NOT NULL REFERENCES room_photos(id) ON DELETE CASCADE,
    mask_path      text NOT NULL,
    color_hex      text NOT NULL CHECK (color_hex ~ '^#[0-9a-f]{6}$'),
    color_name     text,
    product_id     uuid REFERENCES products(id),
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX paint_layers_photo_idx ON paint_layers (room_photo_id, created_at);

ALTER TABLE paint_layers ENABLE ROW LEVEL SECURITY;
