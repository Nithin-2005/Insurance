-- V3 workload-specific indexes for policies_db (each maps to a concrete query)
CREATE INDEX IF NOT EXISTS ix_policies_customer_status ON policies (customer_id, status);   -- dashboard "Active Policies"
CREATE INDEX IF NOT EXISTS ix_policies_renewal_due ON policies (end_date) WHERE status = 'active';  -- reminder CronJob
CREATE INDEX IF NOT EXISTS ix_policy_types_active ON policy_types (category) WHERE is_active;
