CREATE TABLE ai_conversations (
	customer_id UUID NOT NULL, 
	channel VARCHAR(20) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_ai_conversations PRIMARY KEY (id)
);

CREATE INDEX ix_ai_conversations_customer_id ON ai_conversations (customer_id);

CREATE TABLE ai_eval_runs (
	run_label VARCHAR(80) NOT NULL, 
	git_sha VARCHAR(40), 
	passed BOOLEAN NOT NULL, 
	metrics JSONB NOT NULL, 
	failures JSONB NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_ai_eval_runs PRIMARY KEY (id)
);

CREATE INDEX ix_ai_eval_runs_created_at ON ai_eval_runs (created_at);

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

CREATE TABLE recommendations (
	customer_id UUID NOT NULL, 
	input_snapshot JSONB NOT NULL, 
	output JSONB NOT NULL, 
	top_policy_code VARCHAR(40), 
	model_version VARCHAR(40) NOT NULL, 
	feedback VARCHAR(20), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_recommendations PRIMARY KEY (id)
);

CREATE INDEX ix_recommendations_created_at ON recommendations (created_at);

CREATE INDEX ix_recommendations_customer_id ON recommendations (customer_id);

CREATE INDEX ix_recommendations_top_policy_code ON recommendations (top_policy_code);

CREATE TABLE risk_analysis (
	subject_type VARCHAR(10) NOT NULL, 
	subject_id UUID NOT NULL, 
	score FLOAT NOT NULL, 
	band VARCHAR(10) NOT NULL, 
	confidence FLOAT, 
	factors JSONB NOT NULL, 
	model_version VARCHAR(40) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_risk_analysis PRIMARY KEY (id), 
	CONSTRAINT ck_risk_analysis_subject_type CHECK (subject_type IN ('customer','claim')), 
	CONSTRAINT ck_risk_analysis_score_range CHECK (score >= 0 AND score <= 100)
);

CREATE INDEX ix_risk_analysis_band ON risk_analysis (band);

CREATE INDEX ix_risk_analysis_created_at ON risk_analysis (created_at);

CREATE INDEX ix_risk_analysis_subject_id ON risk_analysis (subject_id);

CREATE TABLE ai_messages (
	conversation_id UUID NOT NULL, 
	role VARCHAR(10) NOT NULL, 
	content TEXT NOT NULL, 
	intent VARCHAR(30), 
	citations JSONB NOT NULL, 
	guardrails JSONB NOT NULL, 
	context_meta JSONB NOT NULL, 
	groundedness FLOAT, 
	latency_ms FLOAT, 
	prompt_tokens INTEGER, 
	completion_tokens INTEGER, 
	model VARCHAR(60), 
	prompt_version VARCHAR(30), 
	feedback INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	CONSTRAINT pk_ai_messages PRIMARY KEY (id), 
	CONSTRAINT ck_ai_messages_role CHECK (role IN ('user','assistant')), 
	CONSTRAINT fk_ai_messages_conversation_id_ai_conversations FOREIGN KEY(conversation_id) REFERENCES ai_conversations (id) ON DELETE CASCADE
);

CREATE INDEX ix_ai_messages_conversation_id ON ai_messages (conversation_id);

CREATE INDEX ix_ai_messages_created_at ON ai_messages (created_at);

CREATE INDEX ix_ai_messages_intent ON ai_messages (intent);
