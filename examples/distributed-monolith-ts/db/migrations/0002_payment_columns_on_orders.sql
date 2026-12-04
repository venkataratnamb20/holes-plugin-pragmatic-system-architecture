-- Checkout page shows the payment state together with the order, so store it on the order row.
ALTER TABLE orders ADD COLUMN payment_id UUID;
ALTER TABLE orders ADD COLUMN payment_status VARCHAR(16);
CREATE INDEX idx_payments_gateway_reference ON payments (gateway_reference);
