-- Money is stored in integer cents everywhere else; make products consistent.
ALTER TABLE products ALTER COLUMN unit_price TYPE INTEGER USING (unit_price * 100)::INTEGER;
ALTER TABLE products RENAME COLUMN unit_price TO price_cents;
