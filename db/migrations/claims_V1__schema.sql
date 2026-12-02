CREATE TABLE audit_logs (
	actor_id UUID, 
	action VARCHAR(100) NOT NULL, 
	resource_type VARCHAR(60) NOT NULL, 
	resource_id VARCHAR(64), 
	details JSONB NOT NULL, 
	ip_address VARCHAR(45), 
	correlation_id VARCHAR(64), 
	occurred_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	prev_hash VARCHAR(64) NOT NULL, 
	row_hash VARCHAR(64) NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_audit_logs PRIMARY KEY (id)
);

CREATE INDEX ix_audit_logs_action ON audit_logs (action);

CREATE INDEX ix_audit_logs_actor_id ON audit_logs (actor_id);

CREATE INDEX ix_audit_logs_occurred_at ON audit_logs (occurred_at);

CREATE TABLE claims (
	claim_number VARCHAR(30) NOT NULL, 
	policy_id UUID NOT NULL, 
	customer_id UUID NOT NULL, 
	claim_type VARCHAR(30) NOT NULL, 
	incident_date DATE NOT NULL, 
	description TEXT NOT NULL, 
	amount_claimed NUMERIC(14, 2) NOT NULL, 
	amount_approved NUMERIC(14, 2), 
	status VARCHAR(20) NOT NULL, 
	fraud_score DOUBLE PRECISION, 
	fraud_band VARCHAR(10), 
	ai_validation JSONB NOT NULL, 
	assigned_to UUID, 
	decision_reason VARCHAR(500), 
	decided_at TIMESTAMP WITH TIME ZONE, 
	version INTEGER NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_claims PRIMARY KEY (id), 
	CONSTRAINT ck_claims_status CHECK (status IN ('submitted', 'under_review', 'investigation', 'approved', 'rejected', 'paid', 'withdrawn')), 
	CONSTRAINT ck_claims_claim_type CHECK (claim_type IN ('hospitalisation','accident','death','theft','fire','flood','vehicle_damage','travel_medical','other')), 
	CONSTRAINT ck_claims_amount_positive CHECK (amount_claimed > 0), 
	CONSTRAINT ck_claims_approved_le_claimed CHECK (amount_approved IS NULL OR amount_approved <= amount_claimed), 
	CONSTRAINT ck_claims_fraud_range CHECK (fraud_score IS NULL OR (fraud_score >= 0 AND fraud_score <= 1)), 
	CONSTRAINT uq_claims_claim_number UNIQUE (claim_number)
);

CREATE INDEX ix_claims_assigned_to ON claims (assigned_to);

CREATE INDEX ix_claims_customer_id ON claims (customer_id);

CREATE INDEX ix_claims_fraud_band ON claims (fraud_band);

CREATE INDEX ix_claims_policy_id ON claims (policy_id);

CREATE INDEX ix_claims_status ON claims (status);

CREATE TABLE outbox (
	topic VARCHAR(80) NOT NULL, 
	event_type VARCHAR(120) NOT NULL, 
	payload JSONB NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	published_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	CONSTRAINT pk_outbox PRIMARY KEY (id)
);

CREATE TABLE claim_documents (
	claim_id UUID NOT NULL, 
	doc_type VARCHAR(40) NOT NULL, 
	file_name VARCHAR(255) NOT NULL, 
	content_type VARCHAR(100) NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	blob_uri VARCHAR(500) NOT NULL, 
	scan_status VARCHAR(10) NOT NULL, 
	extracted JSONB NOT NULL, 
	uploaded_by UUID NOT NULL, 
	uploaded_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_claim_documents PRIMARY KEY (id), 
	CONSTRAINT ck_claim_documents_size_limit CHECK (size_bytes > 0 AND size_bytes <= 10485760), 
	CONSTRAINT ck_claim_documents_scan_status CHECK (scan_status IN ('pending','clean','infected')), 
	CONSTRAINT fk_claim_documents_claim_id_claims FOREIGN KEY(claim_id) REFERENCES claims (id) ON DELETE CASCADE
);

CREATE INDEX ix_claim_documents_claim_id ON claim_documents (claim_id);

CREATE INDEX ix_claim_documents_sha256 ON claim_documents (sha256);

CREATE TABLE claim_events (
	claim_id UUID NOT NULL, 
	from_status VARCHAR(20), 
	to_status VARCHAR(20) NOT NULL, 
	actor_id UUID, 
	actor_type VARCHAR(20) NOT NULL, 
	note TEXT, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_claim_events PRIMARY KEY (id), 
	CONSTRAINT fk_claim_events_claim_id_claims FOREIGN KEY(claim_id) REFERENCES claims (id) ON DELETE CASCADE
);

CREATE INDEX ix_claim_events_claim_id ON claim_events (claim_id);
