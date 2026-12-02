-- V3 workload-specific indexes for payments_db (each maps to a concrete query)
CREATE INDEX IF NOT EXISTS ix_payments_customer_created ON payments (customer_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_invoices_due ON invoices (customer_id, due_date) WHERE status = 'issued';  -- "Premium Due"
CREATE INDEX IF NOT EXISTS ix_transactions_month ON transactions (date_trunc('month', created_at AT TIME ZONE 'UTC'), type);  -- revenue analytics
-- Ledger is immutable: corrections are compensating entries
CREATE TRIGGER trg_tx_immutable BEFORE UPDATE OR DELETE ON transactions FOR EACH ROW EXECUTE FUNCTION forbid_audit_mutation();
