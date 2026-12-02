-- V3 workload-specific indexes for ai_db (each maps to a concrete query)
CREATE INDEX IF NOT EXISTS ix_ai_messages_conv ON ai_messages (conversation_id, created_at);
CREATE INDEX IF NOT EXISTS ix_ai_messages_violations ON ai_messages USING gin (guardrails jsonb_path_ops);  -- hallucination dashboard
CREATE INDEX IF NOT EXISTS ix_risk_subject_latest ON risk_analysis (subject_type, subject_id, created_at DESC);
-- Retention: conversations older than 180 days are purged by a scheduled job (DPDP storage limitation)
