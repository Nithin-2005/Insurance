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

CREATE TABLE outbox (
	topic VARCHAR(80) NOT NULL, 
	event_type VARCHAR(120) NOT NULL, 
	payload JSONB NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	published_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	CONSTRAINT pk_outbox PRIMARY KEY (id)
);

CREATE TABLE roles (
	id SERIAL NOT NULL, 
	name VARCHAR(40) NOT NULL, 
	description VARCHAR(200), 
	CONSTRAINT pk_roles PRIMARY KEY (id), 
	CONSTRAINT uq_roles_name UNIQUE (name)
);

CREATE TABLE users (
	email VARCHAR(254) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	full_name VARCHAR(120) NOT NULL, 
	phone VARCHAR(20), 
	date_of_birth DATE, 
	gender VARCHAR(20), 
	occupation VARCHAR(80), 
	city VARCHAR(80), 
	state VARCHAR(80), 
	country VARCHAR(2) NOT NULL, 
	family_size INTEGER NOT NULL, 
	customer_type VARCHAR(20) NOT NULL, 
	annual_income_enc TEXT, 
	health_declaration_enc TEXT, 
	health_consent_at TIMESTAMP WITH TIME ZONE, 
	ai_profiling_consent BOOLEAN NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	kyc_status VARCHAR(20) NOT NULL, 
	mfa_enabled BOOLEAN NOT NULL, 
	mfa_secret_enc TEXT, 
	failed_login_count INTEGER NOT NULL, 
	locked_until TIMESTAMP WITH TIME ZONE, 
	last_login_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_users PRIMARY KEY (id), 
	CONSTRAINT ck_users_status CHECK (status IN ('pending_kyc','active','suspended','closed'))
);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE INDEX ix_users_status ON users (status);

CREATE TABLE kyc_documents (
	user_id UUID NOT NULL, 
	doc_type VARCHAR(30) NOT NULL, 
	doc_number_index VARCHAR(64) NOT NULL, 
	doc_number_last4 VARCHAR(4) NOT NULL, 
	blob_uri VARCHAR(500), 
	status VARCHAR(20) NOT NULL, 
	auto_check_score INTEGER, 
	reviewed_by UUID, 
	reviewed_at TIMESTAMP WITH TIME ZONE, 
	rejection_reason VARCHAR(300), 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_kyc_documents PRIMARY KEY (id), 
	CONSTRAINT ck_kyc_documents_doc_type CHECK (doc_type IN ('aadhaar','pan','passport','driving_license','cin')), 
	CONSTRAINT ck_kyc_documents_status CHECK (status IN ('pending','verified','rejected')), 
	CONSTRAINT fk_kyc_documents_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_kyc_documents_doc_number_index ON kyc_documents (doc_number_index);

CREATE INDEX ix_kyc_documents_user_id ON kyc_documents (user_id);

CREATE TABLE refresh_tokens (
	user_id UUID NOT NULL, 
	jti VARCHAR(64) NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	revoked BOOLEAN NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_refresh_tokens PRIMARY KEY (id), 
	CONSTRAINT fk_refresh_tokens_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	CONSTRAINT uq_refresh_tokens_jti UNIQUE (jti)
);

CREATE INDEX ix_refresh_tokens_user_id ON refresh_tokens (user_id);

CREATE TABLE user_roles (
	user_id UUID NOT NULL, 
	role_id INTEGER NOT NULL, 
	CONSTRAINT pk_user_roles PRIMARY KEY (user_id, role_id), 
	CONSTRAINT fk_user_roles_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	CONSTRAINT fk_user_roles_role_id_roles FOREIGN KEY(role_id) REFERENCES roles (id) ON DELETE RESTRICT
);
