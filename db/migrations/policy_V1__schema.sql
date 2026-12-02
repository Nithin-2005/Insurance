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

CREATE TABLE policy_types (
	code VARCHAR(40) NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	category VARCHAR(20) NOT NULL, 
	description TEXT NOT NULL, 
	rate_per_thousand NUMERIC(8, 4) NOT NULL, 
	min_age INTEGER NOT NULL, 
	max_age INTEGER NOT NULL, 
	min_sum_insured NUMERIC(14, 2) NOT NULL, 
	max_sum_insured NUMERIC(14, 2) NOT NULL, 
	term_months INTEGER NOT NULL, 
	max_members INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_policy_types PRIMARY KEY (id), 
	CONSTRAINT ck_policy_types_category CHECK (category IN ('health', 'life', 'motor', 'home', 'travel', 'group_health')), 
	CONSTRAINT ck_policy_types_age_range CHECK (min_age >= 0 AND max_age >= min_age), 
	CONSTRAINT ck_policy_types_si_range CHECK (min_sum_insured > 0 AND max_sum_insured >= min_sum_insured), 
	CONSTRAINT uq_policy_types_code UNIQUE (code)
);

CREATE INDEX ix_policy_types_category ON policy_types (category);

CREATE INDEX ix_policy_types_is_active ON policy_types (is_active);

CREATE TABLE benefits (
	policy_type_id UUID NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	description TEXT, 
	coverage_limit NUMERIC(14, 2), 
	waiting_period_days INTEGER NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_benefits PRIMARY KEY (id), 
	CONSTRAINT uq_benefits_policy_type_id UNIQUE (policy_type_id, name), 
	CONSTRAINT fk_benefits_policy_type_id_policy_types FOREIGN KEY(policy_type_id) REFERENCES policy_types (id) ON DELETE CASCADE
);

CREATE INDEX ix_benefits_policy_type_id ON benefits (policy_type_id);

CREATE TABLE policies (
	policy_number VARCHAR(30) NOT NULL, 
	customer_id UUID NOT NULL, 
	policy_type_id UUID NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	sum_insured NUMERIC(14, 2) NOT NULL, 
	premium_amount NUMERIC(12, 2) NOT NULL, 
	annual_premium NUMERIC(12, 2) NOT NULL, 
	premium_frequency VARCHAR(10) NOT NULL, 
	next_due_date DATE, 
	start_date DATE NOT NULL, 
	end_date DATE NOT NULL, 
	renewal_count INTEGER NOT NULL, 
	claims_count INTEGER NOT NULL, 
	risk_score INTEGER, 
	insured_members JSONB NOT NULL, 
	nominee JSONB, 
	cancelled_at TIMESTAMP WITH TIME ZONE, 
	cancellation_reason VARCHAR(300), 
	version INTEGER NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_policies PRIMARY KEY (id), 
	CONSTRAINT ck_policies_status CHECK (status IN ('pending_payment','active','lapsed','cancelled','expired')), 
	CONSTRAINT ck_policies_frequency CHECK (premium_frequency IN ('monthly','quarterly','annual')), 
	CONSTRAINT ck_policies_dates CHECK (end_date > start_date), 
	CONSTRAINT ck_policies_amounts CHECK (sum_insured > 0 AND premium_amount > 0), 
	CONSTRAINT uq_policies_policy_number UNIQUE (policy_number), 
	CONSTRAINT fk_policies_policy_type_id_policy_types FOREIGN KEY(policy_type_id) REFERENCES policy_types (id) ON DELETE RESTRICT
);

CREATE INDEX ix_policies_customer_id ON policies (customer_id);

CREATE INDEX ix_policies_end_date ON policies (end_date);

CREATE INDEX ix_policies_next_due_date ON policies (next_due_date);

CREATE INDEX ix_policies_policy_type_id ON policies (policy_type_id);

CREATE INDEX ix_policies_status ON policies (status);
