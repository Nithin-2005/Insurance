-- V3 workload-specific indexes for claims_db (each maps to a concrete query)
CREATE INDEX IF NOT EXISTS ix_claims_customer_created ON claims (customer_id, created_at DESC);  -- "Track Claim"
CREATE INDEX IF NOT EXISTS ix_claims_open_queue ON claims (status, created_at)
  WHERE status IN ('submitted','under_review','investigation');                              -- adjuster work queue
CREATE INDEX IF NOT EXISTS ix_claims_fraud_high ON claims (fraud_score DESC) WHERE fraud_band = 'high';  -- SIU
CREATE INDEX IF NOT EXISTS ix_claims_ai_validation ON claims USING gin (ai_validation jsonb_path_ops);
CREATE INDEX IF NOT EXISTS ix_claim_events_claim_time ON claim_events (claim_id, created_at);
-- Defence in depth for the read-replica used by reporting: customers' rows only via RLS
ALTER TABLE claims ENABLE ROW LEVEL SECURITY;
CREATE POLICY claims_owner ON claims USING (
  current_setting('app.customer_id', true) IS NULL OR customer_id::text = current_setting('app.customer_id', true));
