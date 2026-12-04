-- Record the condition a tool came back in. Nullable so that the previous release keeps working.
ALTER TABLE loans.loans ADD COLUMN returned_condition TEXT;
