-- V3 workload-specific indexes for users_db (each maps to a concrete query)
CREATE INDEX IF NOT EXISTS ix_users_email_lower ON users (lower(email));                    -- login, uniqueness check
CREATE INDEX IF NOT EXISTS ix_users_name_trgm ON users USING gin (full_name gin_trgm_ops);  -- admin "View Users" search
CREATE INDEX IF NOT EXISTS ix_kyc_pending ON kyc_documents (created_at) WHERE status = 'pending';  -- Approve KYC queue
CREATE INDEX IF NOT EXISTS ix_refresh_active ON refresh_tokens (user_id) WHERE revoked = false;
ALTER TABLE users ADD CONSTRAINT ck_users_email_format CHECK (email ~* '^[^@\s]+@[^@\s]+\.[^@\s]+$');
