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

CREATE TABLE notifications (
	recipient_id UUID, 
	channel VARCHAR(10) NOT NULL, 
	destination_masked VARCHAR(120) NOT NULL, 
	template_code VARCHAR(60), 
	subject VARCHAR(200), 
	body TEXT NOT NULL, 
	category VARCHAR(30) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	attempts INTEGER NOT NULL, 
	provider_ref VARCHAR(100), 
	error VARCHAR(300), 
	source_event_id UUID, 
	meta JSONB NOT NULL, 
	sent_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_notifications PRIMARY KEY (id), 
	CONSTRAINT uq_notifications_source_event_id UNIQUE (source_event_id, channel), 
	CONSTRAINT ck_notifications_status CHECK (status IN ('queued','sent','failed','suppressed')), 
	CONSTRAINT ck_notifications_channel CHECK (channel IN ('email','sms'))
);

CREATE INDEX ix_notifications_category ON notifications (category);

CREATE INDEX ix_notifications_recipient_id ON notifications (recipient_id);

CREATE INDEX ix_notifications_status ON notifications (status);

CREATE TABLE templates (
	code VARCHAR(60) NOT NULL, 
	channel VARCHAR(10) NOT NULL, 
	locale VARCHAR(10) NOT NULL, 
	subject VARCHAR(200), 
	body TEXT NOT NULL, 
	version INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_templates PRIMARY KEY (id), 
	CONSTRAINT uq_templates_code UNIQUE (code, channel, locale), 
	CONSTRAINT ck_templates_channel CHECK (channel IN ('email','sms'))
);

CREATE INDEX ix_templates_code ON templates (code);
