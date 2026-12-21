-- Starting data for the catalog: stores and categories.
-- Safe to run many times: rows that already exist are left alone (ON CONFLICT DO NOTHING).
-- Add new stores and categories HERE (not only by hand in the dashboard), so every
-- database we create (dev, production, a teammate's test) gets the same starting data.

INSERT INTO retailers (name, website_url, data_permission, permission_notes) VALUES
    ('Vega', 'https://vega.am', 'none', 'Product data and image reuse permission not yet confirmed')
ON CONFLICT (name) DO NOTHING;

INSERT INTO categories (slug, name, kind) VALUES
    ('furniture', 'Furniture', 'group')
ON CONFLICT (slug) DO NOTHING;

INSERT INTO categories (slug, name, kind, parent_id)
SELECT 'sofa', 'Sofas', 'furniture', id FROM categories WHERE slug = 'furniture'
ON CONFLICT (slug) DO NOTHING;
