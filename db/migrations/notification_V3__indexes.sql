-- V3 workload-specific indexes for notifications_db (each maps to a concrete query)
CREATE INDEX IF NOT EXISTS ix_notifications_recipient ON notifications (recipient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_notifications_retry ON notifications (created_at) WHERE status = 'failed';
