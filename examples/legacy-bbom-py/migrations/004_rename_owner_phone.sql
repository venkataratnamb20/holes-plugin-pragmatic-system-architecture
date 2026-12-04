-- The SMS provider only accepts mobile numbers; landline numbers were never used anyway.
ALTER TABLE owners RENAME COLUMN phone TO mobile_phone;
