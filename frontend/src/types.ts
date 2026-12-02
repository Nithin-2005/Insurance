export type Role = "customer" | "agent" | "claims_adjuster" | "fraud_analyst" | "admin";

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  roles: Role[];
}

export interface Profile {
  id: string;
  email: string;
  full_name: string;
  phone: string | null;
  date_of_birth: string | null;
  occupation: string | null;
  city: string | null;
  state: string | null;
  family_size: number;
  customer_type: "individual" | "corporate";
  status: "pending_kyc" | "active" | "suspended" | "closed";
  kyc_status: string;
  mfa_enabled: boolean;
  roles: Role[];
  created_at: string;
}

export interface Benefit {
  id: string;
  name: string;
  description: string | null;
  coverage_limit: string | null;
  waiting_period_days: number;
}

export interface PolicyType {
  id: string;
  code: string;
  name: string;
  category: string;
  description: string;
  rate_per_thousand: string;
  min_age: number;
  max_age: number;
  min_sum_insured: string;
  max_sum_insured: string;
  term_months: number;
  max_members: number;
  is_active: boolean;
  benefits: Benefit[];
}

export interface Member {
  name: string;
  relation: "self" | "spouse" | "child" | "parent" | "employee";
  age: number;
}

export interface Policy {
  id: string;
  policy_number: string;
  customer_id: string;
  status: "pending_payment" | "active" | "lapsed" | "cancelled" | "expired";
  sum_insured: string;
  premium_amount: string;
  annual_premium: string;
  premium_frequency: string;
  next_due_date: string | null;
  start_date: string;
  end_date: string;
  renewal_count: number;
  claims_count: number;
  insured_members: Member[];
  policy_type: PolicyType;
}

export interface ClaimEvent {
  from_status: string | null;
  to_status: string;
  actor_type: string;
  note: string | null;
  created_at: string;
}

export interface ClaimDoc {
  id: string;
  doc_type: string;
  file_name: string;
  size_bytes: number;
  scan_status: string;
  uploaded_at: string;
}

export interface Claim {
  id: string;
  claim_number: string;
  policy_id: string;
  customer_id: string;
  claim_type: string;
  incident_date: string;
  description: string;
  amount_claimed: string;
  amount_approved: string | null;
  status: string;
  fraud_score: number | null;
  fraud_band: "low" | "medium" | "high" | null;
  decision_reason: string | null;
  created_at: string;
  documents: ClaimDoc[];
  events: ClaimEvent[];
  ai_validation?: { reasons?: string[]; model_version?: string; confidence?: number };
}

export interface Invoice {
  id: string;
  invoice_number: string;
  policy_id: string;
  policy_number: string | null;
  description: string;
  subtotal: string;
  tax: string;
  total: string;
  due_date: string;
  status: string;
}

export interface Payment {
  id: string;
  payment_ref: string;
  amount: string;
  method: string;
  status: string;
  failure_reason: string | null;
  paid_at: string | null;
  created_at: string;
}

export interface Recommendation {
  policy_code: string;
  policy_name: string;
  category: string;
  recommended_sum_insured: number;
  premium_estimate: number;
  risk_score: number;
  fit_score: number;
  rationale: string[];
}

export interface RecommendResponse {
  recommendations: Recommendation[];
  risk: { risk_score: number; risk_band: string; factors: { factor: string; points: number; detail: string }[] };
}

export interface ChatResponse {
  conversation_id: string;
  message_id: string;
  answer: string;
  citations: string[];
  intent: string;
  escalate: boolean;
  suggestions: string[];
}

export interface EvalRun {
  id: string;
  label: string;
  passed: boolean;
  metrics: Record<string, Record<string, number | boolean>>;
  failures: { suite: string; case: string; reason: string }[];
  created_at: string;
}

export interface AiMetrics {
  conversations: number;
  avg_groundedness: number;
  hallucination_rate: number;
  guardrail_violations: Record<string, number>;
  escalation_rate: number;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  thumbs_up_ratio: number | null;
  intents: Record<string, number>;
  recommendations_by_product: Record<string, number>;
}
