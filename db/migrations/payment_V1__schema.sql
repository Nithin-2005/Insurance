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

CREATE TABLE invoices (
	invoice_number VARCHAR(30) NOT NULL, 
	customer_id UUID NOT NULL, 
	policy_id UUID NOT NULL, 
	policy_number VARCHAR(30), 
	description VARCHAR(200) NOT NULL, 
	subtotal NUMERIC(12, 2) NOT NULL, 
	tax NUMERIC(12, 2) NOT NULL, 
	total NUMERIC(12, 2) NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	due_date DATE NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	line_items JSONB NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_invoices PRIMARY KEY (id), 
	CONSTRAINT ck_invoices_status CHECK (status IN ('issued','paid','void','refunded')), 
	CONSTRAINT ck_invoices_total_math CHECK (total = subtotal + tax), 
	CONSTRAINT ck_invoices_non_negative CHECK (subtotal >= 0 AND tax >= 0), 
	CONSTRAINT uq_invoices_invoice_number UNIQUE (invoice_number)
);

CREATE INDEX ix_invoices_customer_id ON invoices (customer_id);

CREATE INDEX ix_invoices_due_date ON invoices (due_date);

CREATE INDEX ix_invoices_policy_id ON invoices (policy_id);

CREATE INDEX ix_invoices_status ON invoices (status);

CREATE TABLE outbox (
	topic VARCHAR(80) NOT NULL, 
	event_type VARCHAR(120) NOT NULL, 
	payload JSONB NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	published_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	CONSTRAINT pk_outbox PRIMARY KEY (id)
);

CREATE TABLE payments (
	payment_ref VARCHAR(40) NOT NULL, 
	idempotency_key VARCHAR(80) NOT NULL, 
	customer_id UUID NOT NULL, 
	policy_id UUID NOT NULL, 
	invoice_id UUID, 
	amount NUMERIC(12, 2) NOT NULL, 
	refunded_amount NUMERIC(12, 2) NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	method VARCHAR(12) NOT NULL, 
	gateway VARCHAR(30) NOT NULL, 
	gateway_ref VARCHAR(80), 
	status VARCHAR(20) NOT NULL, 
	failure_reason VARCHAR(200), 
	paid_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_payments PRIMARY KEY (id), 
	CONSTRAINT ck_payments_amount_positive CHECK (amount > 0), 
	CONSTRAINT ck_payments_refund_le_amount CHECK (refunded_amount >= 0 AND refunded_amount <= amount), 
	CONSTRAINT ck_payments_status CHECK (status IN ('initiated','succeeded','failed','refunded','partially_refunded')), 
	CONSTRAINT ck_payments_method CHECK (method IN ('upi','card','netbanking','wallet','autodebit')), 
	CONSTRAINT uq_payments_payment_ref UNIQUE (payment_ref), 
	CONSTRAINT uq_payments_idempotency_key UNIQUE (idempotency_key), 
	CONSTRAINT fk_payments_invoice_id_invoices FOREIGN KEY(invoice_id) REFERENCES invoices (id) ON DELETE RESTRICT
);

CREATE INDEX ix_payments_customer_id ON payments (customer_id);

CREATE INDEX ix_payments_invoice_id ON payments (invoice_id);

CREATE INDEX ix_payments_paid_at ON payments (paid_at);

CREATE INDEX ix_payments_policy_id ON payments (policy_id);

CREATE INDEX ix_payments_status ON payments (status);

CREATE TABLE transactions (
	payment_id UUID, 
	claim_id UUID, 
	customer_id UUID NOT NULL, 
	type VARCHAR(10) NOT NULL, 
	direction VARCHAR(6) NOT NULL, 
	amount NUMERIC(14, 2) NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	gateway_ref VARCHAR(80), 
	status VARCHAR(12) NOT NULL, 
	meta JSONB NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_transactions PRIMARY KEY (id), 
	CONSTRAINT ck_transactions_type CHECK (type IN ('charge','refund','payout')), 
	CONSTRAINT ck_transactions_direction CHECK (direction IN ('credit','debit')), 
	CONSTRAINT ck_transactions_amount_positive CHECK (amount > 0), 
	CONSTRAINT fk_transactions_payment_id_payments FOREIGN KEY(payment_id) REFERENCES payments (id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX ix_transactions_claim_id ON transactions (claim_id);

CREATE INDEX ix_transactions_created_at ON transactions (created_at);

CREATE INDEX ix_transactions_customer_id ON transactions (customer_id);

CREATE INDEX ix_transactions_payment_id ON transactions (payment_id);
