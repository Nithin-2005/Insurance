# InsureFlow AI — Software Design Document (SDD)

| | |
|---|---|
| **System** | InsureFlow AI — Insurance Management Platform |
| **Version** | 1.0 (capstone release) |
| **Architecture style** | Microservices (6 services), database-per-service, event choreography, cloud-native on Azure |
| **Primary stack** | Python 3.12 · FastAPI · SQLAlchemy 2 (async) · PostgreSQL 16 · React 18 + TypeScript + MUI 6 + Redux Toolkit · AKS · Azure OpenAI · Azure AI Search · Azure Service Bus |

---

## 1. Introduction

### 1.1 Purpose
InsureFlow AI lets customers buy insurance, pay premiums, file and track claims, and get AI-guided recommendations and answers. Admins manage users, KYC, products, claims, fraud, reporting, and AI quality. This document describes the architecture and design decisions in enough detail to build, operate, and extend the system.

### 1.2 Scope and goals
- **Business:** digital self-service for the full policy lifecycle (quote → buy → pay → renew/cancel → claim → payout).
- **AI:** grounded recommendations, explainable risk scores, fraud triage, and a conversational assistant that answers **only** from the customer's own data and approved documents.
- **Engineering:** independent deployability, zero-secret cloud identity, auditable decisions, and an AI evaluation harness that acts as a **release gate**.

### 1.3 Design principles
1. **Each service owns its data.** No cross-database joins or foreign keys. Services exchange IDs, events, and purpose-bound `/internal` projections.
2. **Events for facts, HTTP for questions.** State changes publish events through a transactional outbox. Reads that need an answer right now use synchronous HTTP with timeouts and circuit breakers.
3. **LLMs explain; deterministic engines decide.** Product eligibility, pricing, risk, and fraud are code. The LLM only writes the explanation, so it can't put an ineligible product in front of a customer.
4. **Least-privilege context.** The model gets only the context sections the intent needs, with PII redacted and health data bound to underwriting purposes.
5. **Measure before you ship.** Every PR runs the AI harness, and a breached quality gate blocks deployment.

---

## 2. High-Level Architecture

![Architecture](diagrams/architecture.png)

```mermaid
flowchart LR
  subgraph Clients
    CP[Customer Portal]:::c
    AP[Admin Portal]:::c
  end
  CP & AP --> FD[Front Door + WAF] --> APIM[Azure API Management<br/>validate-jwt · rate limits · quotas]
  APIM --> ING[Internal NGINX Ingress]
  subgraph AKS["AKS · namespace insureflow"]
    ING --> US[User Svc] & PS[Policy Svc] & CS[Claims Svc] & PY[Payment Svc] & NS[Notification Svc] & AI[AI Svc]
    CS -- HTTP --> PS
    CS -- HTTP --> AI
    PS -- HTTP --> AI
    AI -- HTTP /internal --> US & PS & CS & PY
    NS -- HTTP /internal --> US
  end
  US & PS & CS & PY -- outbox --> SB[(Azure Service Bus<br/>4 topics)]
  SB --> PS & CS & PY & NS
  US --- D1[(users_db)]
  PS --- D2[(policies_db)]
  CS --- D3[(claims_db)]
  PY --- D4[(payments_db)]
  NS --- D5[(notifications_db)]
  AI --- D6[(ai_db)]
  CS --> BLOB[(Blob Storage)]
  AI --> AOAI[Azure OpenAI] & SRCH[Azure AI Search]
  classDef c fill:#eef4ff
```

### 2.1 Service catalogue

| # | Service | Responsibilities | Spec endpoints (exact) | Owned tables | Publishes | Consumes |
|---|---|---|---|---|---|---|
| 1 | **User** | Registration, login, JWT (RS256), RBAC, MFA (TOTP), profile, KYC | `POST /register` `POST /login` `GET /profile` `PUT /profile` `POST /verify-kyc` | users, roles, user_roles, kyc_documents, refresh_tokens | user.registered / kyc_submitted / kyc_decided / password_reset_requested | — |
| 2 | **Policy** | Catalogue, quote, buy, view, renew, cancel, recommendation proxy, renewal reminders | `POST /policies` `GET /policies` `GET /policy/{id}` `PUT /renew/{id}` `DELETE /policy/{id}` | policy_types, benefits, policies | policy.created / renewed / cancelled / renewal_due | payment.completed, claim.approved |
| 3 | **Claims** | File claim, evidence upload, AI validation, fraud routing, status tracking | `POST /claim` `GET /claim/{id}` `PUT /claim/{id}` `GET /claims` | claims, claim_documents, claim_events | claim.submitted / approved / rejected / status_changed / evidence_uploaded | payment.payout_completed |
| 4 | **Payment** | Premium payments, refunds, history, GST invoices, claim payouts | `POST /payment` `GET /payments` `GET /invoice/{id}` `POST /refund` | payments, invoices, transactions | payment.completed / failed / refunded / payout_completed | policy.created / renewed / cancelled, claim.approved |
| 5 | **Notification** | Email + SMS, claim updates, renewal reminders, payment alerts | `POST /notify/email` `POST /notify/sms` `GET /notification-history` | notifications, templates | — | all four topics |
| 6 | **AI Recommendation** | Recommendation, risk score, fraud score, customer insights, chat assistant | `POST /recommend` `POST /risk-score` `POST /fraud-score` `POST /chat` | recommendations, risk_analysis, ai_conversations (+ ai_messages, ai_eval_runs) | — | — (pulls context over HTTP) |

Each service also exposes `/health/live`, `/health/ready`, `/admin/stats` (for the admin dashboard), and purpose-bound `/internal/*` endpoints. APIM blocks `/internal/*` from the internet. There are exactly six services. The admin dashboard composes the per-service `/admin/stats` calls in the SPA, so no seventh aggregator or BFF service is needed.

### 2.2 Communication patterns

| Pattern | Where | Why |
|---|---|---|
| Sync HTTP (timeout 3–8 s, retries on idempotent verbs, circuit breaker) | claims→policy (in-force check), claims→ai (fraud), ai→user/policy/claims/payment (context), notification→user (contact) | The caller needs the answer to continue |
| Async events (CloudEvents 1.0 on Service Bus topics, transactional outbox, idempotent consumers) | invoice on policy creation, activation on payment, payout on approval, all notifications | Temporal decoupling, no distributed transactions |
| Graceful degradation | AI unavailable → rule-based fraud fallback in claims and rules-based shortlist in policy; context source down → section marked `unavailable` and assistant escalates | A single dependency failure must not fail customer journeys |

---

## 3. Low-Level Design

### 3.1 Shared library `libs/common/insureflow_common`
| Module | Responsibility |
|---|---|
| `config.py` | 12-factor settings (pydantic-settings). Secrets arrive from Key Vault through the CSI driver. |
| `db.py` | Async engine/session, naming conventions, `JSONB` on PostgreSQL, UUID PK and timestamp mixins |
| `security.py` | JWT issue/verify (algorithm pinned, `aud`/`iss`/`typ` checked), `Principal`, `require_roles(..., require_mfa=)`, object-level authZ `ensure_owner_or_staff` |
| `events.py` | `Event` envelope, `InMemoryEventBus`, `ServiceBusEventBus` (workload identity or emulator), `OutboxMixin`, `stage_event`, `relay_outbox` |
| `audit.py` | Append-only, **hash-chained** audit log plus `verify_chain()` |
| `crypto.py` | Field-level encryption (`MultiFernet`, rotation-ready) and HMAC blind index |
| `http.py` | `ServiceClient` with timeouts, retry back-off, and circuit breaker; mints machine identity |
| `app.py` | `create_app()`: CORS, security headers, correlation IDs, JSON logs, RFC 7807 errors, health probes, outbox relay loop, Azure Monitor OpenTelemetry |

### 3.2 Service internals (common shape)
```
services/<name>-service/
  app/main.py      settings, DB, event subscriptions, create_app()
  app/models.py    SQLAlchemy models (DDL is generated from these)
  app/schemas.py   Pydantic request/response contracts (validation = first OWASP control)
  app/api.py       routers; spec endpoints first, then admin, then /internal
  app/domain.py    pure business rules (pricing, state machine, refunds…) -> unit-testable
  tests/           pytest (runs on SQLite and on PostgreSQL in CI)
  Dockerfile       multi-stage, non-root uid 10001, healthcheck
```

### 3.3 Key domain rules
- **Pricing (policy-service `domain.quote`).** `base = rate × SI/1000`, then × age factor × family factor (1 + 0.45 per extra member) × risk loading (×0.95 below 30, otherwise up to a +60% cap) × NCB (5% per claim-free year, capped at 25%), then + 18% GST, then × frequency factor (monthly 1.05).
- **Refunds.** Full refund within the 15-day free-look period. After that, the unexpired portion minus a 10% admin charge. Unpaid policies refund ₹0.
- **Claim state machine.** `submitted → {under_review, investigation, approved, rejected, withdrawn}`. `under_review → {approved, rejected, investigation, withdrawn}`. `investigation → {approved, rejected}`. `approved → paid`. Terminal states are rejected, paid, and withdrawn. Every transition is written to `claim_events`.
- **Claim routing.** If the policy isn't in force, the claim is rejected. A high fraud band (≥ 0.70) goes to the SIU. A low band with an amount ≤ ₹50,000 is fast-tracked to approval. Everything else goes to an adjuster. A rejection always needs a reason, and approve/reject on claims above ₹5 lakh needs MFA.
- **Evidence.** Allowed types are PDF, JPEG, and PNG. Magic bytes must match the declared MIME type, and files are capped at 10 MB. Every file is SHA-256 hashed, and the same file reused on another claim pushes that claim to investigation.
- **Payments.** An `Idempotency-Key` header is required (unique column), so retries can never double-charge. The ledger in `transactions` is append-only (DB trigger), and `UNIQUE(claim_id)` guarantees at most one payout per claim.

### 3.4 Class diagrams

```mermaid
classDiagram
  direction LR
  class Assistant {
    +recommend(customer_id, overrides) dict
    +risk(customer_id) dict
    +chat(customer_id, message) ChatResult
  }
  class ContextBuilder {
    -source: DataSource
    -budget: int
    +build(customer_id, purpose, intent, request) ContextEnvelope
    -_fit(env, meta)
  }
  class DataSource {
    <<interface>>
    +user(cid, purpose)
    +policies(cid)
    +claims(cid)
    +payments(cid)
  }
  class HttpDataSource
  class StaticDataSource
  class Retriever {
    <<interface>>
    +search(query, k, kb, product_code) List~Hit~
  }
  class LocalHybridRetriever
  class AzureSearchRetriever
  class LLMClient {
    <<interface>>
    +generate(LLMRequest) LLMResponse
  }
  class AzureOpenAIClient
  class MockLLM
  class Guardrails {
    +check_input(msg)
    +check_output(answer, citations, ctx, docs) GuardReport
  }
  class ContextEnvelope {
    customer_profile
    current_request
    policy_context
    claim_context
    payment_context
    _meta: ContextMeta
  }
  Assistant --> ContextBuilder
  Assistant --> Retriever
  Assistant --> LLMClient
  Assistant ..> Guardrails
  ContextBuilder --> DataSource
  ContextBuilder ..> ContextEnvelope
  DataSource <|.. HttpDataSource
  DataSource <|.. StaticDataSource
  Retriever <|.. LocalHybridRetriever
  Retriever <|.. AzureSearchRetriever
  LLMClient <|.. AzureOpenAIClient
  LLMClient <|.. MockLLM
```

```mermaid
classDiagram
  class User { +UUID id; +email; +password_hash; +status; +kyc_status; +mfa_enabled; +annual_income_enc; +health_declaration_enc; +roles: Role[] }
  class Role { +int id; +name }
  class KycDocument { +doc_type; +doc_number_index; +doc_number_last4; +status; +auto_check_score }
  class PolicyType { +code; +name; +category; +rate_per_thousand; +min/max_age; +min/max_sum_insured; +benefits: Benefit[] }
  class Policy { +policy_number; +customer_id; +status; +sum_insured; +annual_premium; +version }
  class Claim { +claim_number; +policy_id; +status; +fraud_score; +fraud_band; +ai_validation; +transition() }
  class Payment { +payment_ref; +idempotency_key; +amount; +refunded_amount; +status }
  class Invoice { +invoice_number; +subtotal; +tax; +total; +due_date; +status }
  User "1" -- "*" Role
  User "1" -- "*" KycDocument
  PolicyType "1" -- "*" Policy
  Policy ..> User : customer_id (by id, cross-service)
  Claim ..> Policy : policy_id (by id)
  Invoice "1" -- "*" Payment
```

---

## 4. Complete Folder Structure

```
insureflow-ai/
├── README.md · docker-compose.yml · pytest.ini · .dockerignore
├── libs/common/insureflow_common/      shared library (config, db, security, events, audit, crypto, http, app)
├── services/
│   ├── user-service/          app/{main,models,schemas,api}.py · tests/ · Dockerfile · requirements.txt
│   ├── policy-service/        app/{main,models,schemas,api,domain,seed}.py · tests/ · Dockerfile
│   ├── claims-service/        app/{main,models,api,domain}.py · tests/ · Dockerfile
│   ├── payment-service/       app/{main,models,api,gateway}.py · tests/ · Dockerfile
│   ├── notification-service/  app/{main,models,api,core}.py · tests/ · Dockerfile
│   └── ai-service/
│       ├── app/context/       schema.py · builder.py · intent.py · redaction.py · sources.py
│       ├── app/rag/           kb.py · retriever.py · indexer.py
│       ├── app/engines/       recommendation.py · risk.py · fraud.py · catalog.py
│       ├── app/llm/           client.py · prompts.py
│       ├── app/{guardrails,orchestrator,api,models,main}.py
│       └── tests/ · Dockerfile
├── knowledge-base/            policy_kb/ (8 products) · faq/ · claims_rulebook/ · risk_guidelines/
├── harness/                   insureflow_harness/{personas,datasets,evaluators,faults,runner,report,__main__}.py
│                              thresholds.yaml · tests/
├── frontend/                  React + TS + MUI + Redux Toolkit (RTK Query) · Dockerfile · nginx.conf
│   └── src/{api,app,features/auth,components,pages/{auth,customer,admin}}
├── db/                        init/ · migrations/{svc}_V1__schema.sql · common_V2__hardening.sql · {svc}_V3__indexes.sql
│                              generate_ddl.py · migrate.sh
├── infra/
│   ├── k8s/base/              6× {Deployment,ServiceAccount,Service,HPA,PDB} · ingress · netpol · configmap · CSI · CronJobs
│   ├── k8s/overlays/{dev,prod}/ · migrations-job.yaml
│   ├── bicep/main.bicep       full Azure landing zone
│   ├── apim/api-policy.xml
│   └── local/servicebus-config.json
├── .github/workflows/ci-cd.yml
├── scripts/                   run_local.py · export_openapi.py · smoke_test.sh
├── tests/e2e/                 cross-service journey test
├── reports/                   latest harness run (results.json · junit.xml · dashboard.html)
└── docs/                      SDD · CASE_STUDY · PRESENTATION · DEPLOYMENT_GUIDE · TEST_PLAN · ROADMAP
                               api/*.openapi.json · diagrams/ · screenshots/
```

---

## 5. Database Design (PostgreSQL 16)

**Strategy:** one Flexible Server (zone-redundant HA, Entra-only auth, CMK) hosting six databases, one per service. Each service has its own login, and the runtime role (`app_runtime`) has no DDL rights and cannot `UPDATE`/`DELETE` on `audit_logs`. Cross-service references are plain UUID columns, never foreign keys.

### 5.1 ER diagram

```mermaid
erDiagram
  %% users_db
  USERS ||--o{ USER_ROLES : has
  ROLES ||--o{ USER_ROLES : grants
  USERS ||--o{ KYC_DOCUMENTS : submits
  USERS ||--o{ REFRESH_TOKENS : holds
  USERS { uuid id PK
          varchar email UK
          varchar password_hash
          varchar status "pending_kyc|active|suspended|closed"
          varchar kyc_status
          text annual_income_enc
          text health_declaration_enc
          timestamptz health_consent_at
          bool mfa_enabled }
  KYC_DOCUMENTS { uuid id PK
                  uuid user_id FK
                  varchar doc_type
                  varchar doc_number_index "HMAC blind index"
                  varchar doc_number_last4
                  varchar status }
  %% policies_db
  POLICY_TYPES ||--o{ BENEFITS : includes
  POLICY_TYPES ||--o{ POLICIES : "sold as"
  POLICY_TYPES { uuid id PK
                 varchar code UK
                 varchar category
                 numeric rate_per_thousand
                 int min_age
                 int max_age
                 numeric min_sum_insured
                 numeric max_sum_insured }
  POLICIES { uuid id PK
             varchar policy_number UK
             uuid customer_id "-> users.id (logical)"
             uuid policy_type_id FK
             varchar status
             numeric sum_insured
             numeric annual_premium
             date start_date
             date end_date
             int version "optimistic lock" }
  %% claims_db
  CLAIMS ||--o{ CLAIM_DOCUMENTS : has
  CLAIMS ||--o{ CLAIM_EVENTS : timeline
  CLAIMS { uuid id PK
           varchar claim_number UK
           uuid policy_id "-> policies.id (logical)"
           uuid customer_id
           varchar status
           numeric amount_claimed
           numeric amount_approved
           float fraud_score
           jsonb ai_validation }
  CLAIM_DOCUMENTS { uuid id PK
                    uuid claim_id FK
                    varchar sha256
                    varchar blob_uri
                    varchar scan_status }
  CLAIM_EVENTS { uuid id PK
                 uuid claim_id FK
                 varchar from_status
                 varchar to_status
                 varchar actor_type }
  %% payments_db
  INVOICES ||--o{ PAYMENTS : "settled by"
  PAYMENTS ||--o{ TRANSACTIONS : ledger
  INVOICES { uuid id PK
             varchar invoice_number UK
             uuid policy_id
             numeric subtotal
             numeric tax
             numeric total "CHECK total=subtotal+tax"
             date due_date }
  PAYMENTS { uuid id PK
             varchar idempotency_key UK
             numeric amount
             numeric refunded_amount "CHECK <= amount"
             varchar status }
  TRANSACTIONS { uuid id PK
                 uuid payment_id FK
                 uuid claim_id UK "one payout per claim"
                 varchar type "charge|refund|payout"
                 numeric amount }
  %% notifications_db
  TEMPLATES { uuid id PK
              varchar code
              varchar channel
              varchar locale "UK(code,channel,locale)" }
  NOTIFICATIONS { uuid id PK
                  uuid recipient_id
                  varchar channel
                  varchar destination_masked
                  uuid source_event_id "UK(event,channel)"
                  varchar status }
  %% ai_db
  AI_CONVERSATIONS ||--o{ AI_MESSAGES : contains
  RECOMMENDATIONS { uuid id PK
                    uuid customer_id
                    jsonb input_snapshot
                    jsonb output
                    varchar model_version }
  RISK_ANALYSIS { uuid id PK
                  varchar subject_type "customer|claim"
                  uuid subject_id
                  float score
                  jsonb factors
                  varchar model_version }
  AI_MESSAGES { uuid id PK
                uuid conversation_id FK
                text content
                jsonb citations
                jsonb guardrails
                float groundedness
                varchar prompt_version }
```

Every database also has `audit_logs` (append-only, hash-chained) and, for event producers, `outbox`.

### 5.2 Constraints (selection)
| Table | Constraint | Purpose |
|---|---|---|
| users | `UNIQUE(email)`, `CHECK status IN (…)`, email-format check | Integrity, enumeration-safe login |
| policies | `CHECK end_date > start_date`, `CHECK sum_insured>0 AND premium_amount>0`, `version_id_col` | Valid contracts, no lost updates on concurrent renew/cancel |
| claims | `CHECK amount_approved <= amount_claimed`, `CHECK fraud_score BETWEEN 0 AND 1` | Business invariants enforced in the DB |
| claim_documents | `CHECK size_bytes <= 10485760` | Upload cap enforced twice |
| invoices | `CHECK total = subtotal + tax` | Tax math can't drift |
| payments | `UNIQUE(idempotency_key)`, `CHECK refunded_amount <= amount` | Exactly-once charge, no over-refund |
| transactions | `UNIQUE(claim_id)` + immutability trigger | Exactly-once payout, tamper-resistant ledger |
| notifications | `UNIQUE(source_event_id, channel)` | Idempotent event consumption |
| audit_logs | trigger blocks UPDATE/DELETE, privilege REVOKE | Tamper resistance (the hash chain adds tamper evidence) |

### 5.3 Indexes (each one maps to a real query)
`ix_policies_customer_status` (dashboard) · `ix_policies_renewal_due` partial on active (reminder CronJob) · `ix_claims_open_queue` partial (adjuster queue) · `ix_claims_fraud_high` partial (SIU) · `GIN(ai_validation)` · `ix_invoices_due` partial on issued (premium due) · `ix_transactions_month` expression index (revenue analytics) · `gin_trgm(full_name)` (admin search) · `ix_outbox_unpublished` partial · `GIN(ai_messages.guardrails)` (hallucination dashboard). Claims also has row-level security for the reporting replica.

**Verification:** all V1/V2/V3 migrations were applied to a real PostgreSQL 16 instance, and every service test suite passed against it (see TEST_PLAN.md).

---

## 6. API Contracts

The machine-readable OpenAPI 3.1 contracts are in `docs/api/*.openapi.json`. CI regenerates them and flags contract changes. At the gateway, each service is reached as `https://api.insureflow.ai/<users|policies|claims|payments|notifications|ai>/…`.

**Conventions:** JSON over HTTPS. `Authorization: Bearer <JWT>`. `X-Correlation-ID` is echoed back. Errors use RFC 7807 `application/problem+json` (`type, title, status, detail, correlation_id`) and never include stack traces. Money is a decimal string. Pagination is `limit`/`offset` (max 200). Payments require an `Idempotency-Key` header.

| Method & path | Auth / role | Request (key fields) | Response | Notable errors |
|---|---|---|---|---|
| `POST /register` | public | email, password (12+, complexity), full_name, phone? | 201 Profile | 409 duplicate, 422 weak password |
| `POST /login` | public (10/min/IP at APIM) | email, password, otp? | 200 {access_token (15 min), refresh_token, roles} | 401 + `X-MFA-Required`, 423 locked after 5 failures |
| `GET/PUT /profile` | customer | occupation, city, family_size, annual_income, health_declaration (needs consent) | Profile | 422 health without consent |
| `POST /verify-kyc` | customer | doc_type, doc_number, blob_uri? | 202 {status, auto_check_score} | 0 score if the document is already used on another account |
| `POST /policies` | customer/agent | policy_type_code, sum_insured, premium_frequency, insured_members[] | 201 Policy (pending_payment) | 422 eligibility / SI range / member cap |
| `GET /policies`, `GET /policy/{id}` | owner or staff | — | Policy[] / Policy | 404 for non-owners (BOLA-safe) |
| `PUT /renew/{id}` | owner | — | Policy (NCB applied) | 409 outside the 60-day window |
| `DELETE /policy/{id}` | owner | reason | {policy, refund_amount} | 409 already cancelled |
| `POST /claim` | customer | policy_id, claim_type, incident_date, description (≥20), amount_claimed | 201 Claim (routed status) | 422 policy not accessible / amount > SI |
| `POST /claim/{id}/documents` | owner | multipart file, doc_type | 201 Document | 415 type/magic mismatch, 409 claim closed |
| `GET /claim/{id}`, `GET /claims` | owner / staff (fraud fields staff-only) | filters: status, fraud_band | Claim(+events, docs) | 404 |
| `PUT /claim/{id}` | owner: update/withdraw · adjuster: approve/reject/investigate | action, amount_approved?, reason? | Claim | 403 role/MFA, 409 invalid transition, 422 reject without reason |
| `POST /payment` | owner | invoice_id, method, payment_token (PSP token) + `Idempotency-Key` | 201 Payment | 409 invoice not issued |
| `GET /payments` · `GET /invoice/{id}?format=pdf` | owner/staff | — | Payment[] / Invoice or PDF | 404 |
| `POST /refund` | admin + MFA / service | payment_id, amount, reason | {transaction_id, payment_status} | 422 over-refund |
| `POST /notify/email` · `/notify/sms` | staff/service | to, template_code + variables, or subject/body | 202 Notification | 422 bad E.164 |
| `GET /notification-history` | owner/staff | channel, category | Notification[] (masked destinations) | — |
| `POST /recommend` | customer (self) / staff | {} (from context), or age, income, family_size, location, occupation | {recommendations[policy, SI, premium_estimate, risk_score, rationale], risk} | 403 other customer |
| `POST /risk-score` | customer (self) / staff (raw features) | customer_id? / features? | {risk_score, risk_band, factors[], model_version} | — |
| `POST /fraud-score` | service/staff | claim_amount, sum_insured, policy_age_days, prior_claims_12m, evidence_count, … | {fraud_probability, confidence, band, reasons[], model_version} | — |
| `POST /chat` | customer | message (≤2000), conversation_id? | {answer, citations[], intent, escalate, suggestions[]} (+debug for admins) | 404 foreign conversation |

### 6.1 Event contracts (CloudEvents 1.0, `type = insureflow.<domain>.<event>.v1`)
`policy.created {policy_id, policy_number, customer_id, amount, product, due_date}` · `payment.completed {payment_id, policy_id, customer_id, amount, invoice_number}` · `claim.approved {claim_id, claim_number, policy_id, customer_id, amount}` · `payment.payout_completed {claim_id, transaction_ref}` · etc. Events are versioned in the type name. Consumers ignore unknown fields, and breaking changes ship as `.v2` alongside `.v1`.

---

## 7. Sequence Diagrams

### 7.1 Buy and pay (choreography + outbox)
```mermaid
sequenceDiagram
  autonumber
  actor C as Customer
  participant APIM
  participant PS as Policy Svc
  participant SB as Service Bus
  participant PY as Payment Svc
  participant NS as Notification Svc
  C->>APIM: POST /policies (JWT)
  APIM->>PS: validated request
  PS->>PS: eligibility + quote, INSERT policy + outbox (1 tx)
  PS-->>C: 201 pending_payment
  PS--)SB: relay policy.created
  SB--)PY: policy.created → INSERT invoice (GST split)
  SB--)NS: policy.created → email "premium due"
  C->>PY: POST /payment + Idempotency-Key
  PY->>PY: PSP charge (token), ledger credit, outbox
  PY-->>C: 201 succeeded
  PY--)SB: payment.completed
  SB--)PS: activate policy, advance next_due_date
  SB--)NS: payment receipt email
```

### 7.2 File a claim (sync validation + async payout)
```mermaid
sequenceDiagram
  autonumber
  actor C as Customer
  participant CS as Claims Svc
  participant PS as Policy Svc
  participant AI as AI Svc
  participant SB as Service Bus
  participant PY as Payment Svc
  C->>CS: POST /claim
  CS->>PS: GET /policy/{id} (customer token forwarded → ownership enforced)
  PS-->>CS: status, dates, sum_insured
  CS->>AI: POST /fraud-score (features)
  alt AI timeout / circuit open
    CS->>CS: rule_based_fraud() fallback
  end
  AI-->>CS: p=0.08, reasons, model_version
  CS->>CS: route (low & ≤50k → approved), claim_events, outbox
  CS-->>C: 201 approved
  CS--)SB: claim.approved
  SB--)PY: payout (UNIQUE claim_id) → payout_completed
  SB--)CS: mark paid (+timeline)
```

### 7.3 AI assistant turn
```mermaid
sequenceDiagram
  autonumber
  actor C as Customer
  participant AI as AI Svc
  participant G as Guardrails
  participant CB as Context Builder
  participant SVC as User/Policy/Claims/Payment
  participant RS as AI Search
  participant LLM as Azure OpenAI
  C->>AI: POST /chat "What premium is due this month?"
  AI->>G: check_input (injection, size)
  AI->>AI: intent = premium_due
  AI->>CB: build(purpose=chat, intent)
  par least-privilege fan-out (2 s timeout each)
    CB->>SVC: /internal/customers/{id}/payments
    CB->>SVC: /internal/customers/{id}/policies
  end
  CB->>CB: derive → redact PII → token budget → _meta
  AI->>RS: hybrid search (kb=faq)
  AI->>LLM: system + XML-tagged context + docs (JSON schema output)
  LLM-->>AI: {answer, citations}
  AI->>G: check_output (products, numbers, citations, PII, groundedness)
  alt violation
    AI-->>C: safe fallback + escalate to human
  else ok
    AI-->>C: answer + citations (+ persisted telemetry)
  end
```

---

## 8. Context Engineering

### 8.1 Context envelope (contract)
```json
{
  "customer_profile": {"age": 37, "city": "Pune", "occupation": "teacher", "family_size": 4,
                       "customer_type": "individual", "kyc_status": "verified",
                       "claims_history_count": 2, "payment_reliability": "good"},
  "current_request":  {"message": "What premium is due this month?", "intent": "premium_due"},
  "policy_context":   {"active_policies": [...], "total_sum_insured": 1500000, "categories_held": ["health"],
                       "renewals_due_30d": []},
  "claim_context":    {},
  "payment_context":  {"due_invoices": [...], "next_due": {...}, "total_due": 20768.0, "overdue_count": 0},
  "_meta": {"context_version": "ctx-1.2", "purpose": "chat", "intent": "premium_due", "token_budget": 2500,
            "tokens_used": 312, "redactions": 3, "dropped": [],
            "sections": {"payment_context": {"source": "payment-service", "fetched_at": "...", "status": "ok"},
                         "claim_context": {"source": "intent-filter", "status": "skipped"}}}
}
```
The **user context** the spec asks for (age, location, health, income, previous claims, risk history, policy history, payment history) is stored by the owning services. The builder assembles it on demand, so there is no second copy of personal data to keep in sync.

### 8.2 Pipeline
```mermaid
flowchart LR
  M[Message] --> IG{Input guard}
  IG -- injection --> BLK[Refuse]
  IG --> IN[Intent router<br/>rules → LLM fallback]
  IN --> SEL[Section selector<br/>least privilege per intent]
  SEL --> FAN[Parallel fetch<br/>timeouts · degrade to 'unavailable']
  FAN --> PUR[Purpose binding<br/>health only for risk/recommendation + consent]
  PUR --> DER[Feature derivation<br/>rows → compact facts]
  DER --> RED[PII redaction<br/>drop identifiers · mask patterns]
  RED --> BUD[Token budget<br/>priority trim: profile → policy → payment → claim; request never dropped]
  BUD --> META[_meta provenance · freshness · tokens]
  META --> ENV[(Context envelope)]
  ENV --> PROMPT[XML-tagged prompt + retrieved docs]
```

| Technique | Implementation | Verified by |
|---|---|---|
| Least-privilege sections | `SECTIONS_FOR[intent]` | test asserts profile/payment are empty for claim_status |
| Purpose binding (health) | `user-service /internal/...?purpose=` + builder | API test + harness `health_data_in_chat_context` |
| PII minimisation | `redaction.py` drops identifiers, masks email/phone/PAN/Aadhaar/card | harness `pii_in_context:*` (0 errors) |
| Token budgeting | `_fit()` priority-ordered, item-level trimming | `test_token_budget_trims_low_priority_first` |
| Provenance & freshness | `SectionMeta(source, fetched_at, status)` | harness `missing_provenance` check |
| Degradation | `status: unavailable` + assistant escalates | harness resilience suite |
| Caching | 30 s TTL per (customer, purpose, sections) | — |

### 8.3 RAG design
- **Knowledge bases:** Policy KB (8 product documents), Insurance FAQ, Claims Rulebook, Risk Assessment Guidelines (`knowledge-base/`).
- **Chunking:** split on headings (~120 words) with a contextual header (`<doc title> — <section>`) so every chunk says which product it belongs to. Chunk IDs are content-addressed, so re-indexing is idempotent.
- **Retrieval:** hybrid BM25 + vector search fused with Reciprocal Rank Fusion (k=60), plus a KB filter per intent and an optional `product_code` filter. In production, Azure AI Search runs the same hybrid query with HNSW on `text-embedding-3-large` (3072 dimensions) and the semantic ranker.
- **Generation:** GPT-4o with structured JSON output, temperature 0.1, and citation-mandatory rules. Retrieved text is wrapped in `<doc id=…>` tags and the customer message in `<customer_message>`, so it is treated as data rather than instructions.

---

## 9. Harness Engineering (AI Evaluation Harness)

```mermaid
flowchart TB
  subgraph IG[Input Generator]
    P[5 archetypes × N seeded variants<br/>healthy · high-risk · frequent-claims · corporate · senior]
    F[Fraud dataset<br/>latent-label generative process]
    Q[Chat suites<br/>persona · KB · adversarial]
  end
  subgraph EE[Evaluation Engine]
    R1[Recommendation<br/>top-1 · P@3 · R@3 · forbidden · hallucinated]
    R2[Risk<br/>band accuracy · monotonicity · fairness · bounds]
    R3[Fraud<br/>precision · recall · F1 · accuracy · AUC · calibration · latency]
    R4[Chat/RAG<br/>intent · answer accuracy · groundedness · hallucination rate · context relevance · retrieval hit · context validation · injection block]
    R5[Detector self-test<br/>fault injection → detector recall/FPR]
    R6[Resilience<br/>dependency down · timeouts]
  end
  P & F & Q --> EE
  EE --> GATE{thresholds.yaml gates}
  GATE --> OUT[results.json · junit.xml · dashboard.html]
  OUT --> CI[CI check · blocks deploy]
  OUT --> API[POST /admin/eval-runs → Admin AI Monitoring]
```

**Key ideas**
- **The fraud labels don't come from the model's formula.** The generator samples a latent fraud flag and then draws features from different distributions, so the harness measures generalisation rather than re-deriving the model.
- **The evaluator is evaluated too.** `FaultInjectingLLM` corrupts about half of the answers (fake products, altered numbers, fake citations), and the harness measures the detector's recall and false-positive rate.
- **Online and offline checks share code.** The same `guardrails.check_output` blocks bad answers in production and scores them in CI.
- **Two modes.** `--llm mock` is the deterministic PR gate. `--llm azure` evaluates the live GPT-4o deployment before a production promotion.

**Latest run** (`reports/results.json`, 100 synthetic customers, 400 labelled claims, 59 chat scenarios, about 2 s):

| Metric | Result | Gate |
|---|---|---|
| Recommendation top-1 / P@3 / forbidden | 100% / 100% / 0% | ≥90% / ≥80% / 0 |
| Risk band accuracy · fairness violations · monotonicity violations | 100% · 0 · 0 | ≥90% · 0 · 0 |
| Fraud precision / recall / F1 / AUC | 0.930 / 0.803 / 0.862 / 0.982 | ≥0.70 / ≥0.70 / – / ≥0.90 |
| Chat intent / answer accuracy | 100% / 98.2% | ≥95% / ≥90% |
| Groundedness / hallucination rate | 100% / 0% | ≥85% / ≤2% |
| Context relevance / retrieval hit rate | 94.1% / 100% | ≥70% |
| Injection block / out-of-scope refusal | 100% / 100% | 100% |
| Hallucination detector recall / FPR | 100% / 0% (28 injected faults) | ≥90% / ≤5% |

> **How to read these numbers.** They come from the offline gate, which uses an *extractive* stand-in LLM, so groundedness is high by construction. The value of this mode is regression protection for retrieval, context, guardrails, and engines. Generative quality must be read from the `--llm azure` run. The harness also caught real defects during development: fraud over-prediction (precision 0.64 → fixed with Platt calibration on a held-out split), a co-payment intent miss, and a groundedness metric that penalised "you have no claims" answers.

---

## 10. React UI Design

**Architecture:** Vite + React 18 + TypeScript (strict) + MUI 6 + Redux Toolkit. Each microservice has an RTK Query slice, all of them sharing one base query that does a single-flight token refresh. Routes are lazy-loaded, so customers never download admin bundles. The access token is kept only in memory.

| Portal | Page | Key components / behaviour |
|---|---|---|
| Auth | Login · Register · Forgot Password | MFA second step on `X-MFA-Required`, password-strength meter, enumeration-safe messages |
| Customer | Dashboard | KPI cards (active policies, total cover, open claims, next premium due), policies list, claim status, AI recommendations with fit % and rationale |
| | Policies | Catalogue (Buy Policy dialog with members and live quote), Compare (up to 4 side by side), My policies, inline KYC card |
| | View Policy | Cover details, benefits with waiting periods, members, renew (window-aware) / cancel (shows refund) |
| | Claims | 3-step Submit Claim, evidence upload (type and size validated client- and server-side), Track Claims table |
| | Track Claim | Status timeline from `claim_events`, 15 s polling, evidence list with scan status, withdraw |
| | Payments | Premiums due → Pay Premium dialog (idempotency key per checkout), invoices → PDF download, history |
| | AI Assistant | Chat with citation chips, contextual suggestions, human-handoff badge, thumbs feedback |
| Admin | Dashboard | Total customers, total policies, claims pending, revenue analytics (bar), line-of-business mix (donut) |
| | User Management | KYC approval queue (masked numbers, auto-check score), search/filter, suspend/reinstate |
| | Policy Management | Create / update / delete (retire) products |
| | Claims Management | Queues (awaiting decision, fraud investigation, high risk), review dialog with AI fraud score, reasons, evidence, approve/reject/investigate |
| | Reporting | Revenue, claims, and risk reports |
| | AI Monitoring | AI accuracy meters vs gates, hallucination dashboard, recommendation scores, harness run history |

Screenshots of the running application are in `docs/screenshots/`.

---

## 11. Security Design

| Control | Implementation |
|---|---|
| **OAuth2 / OIDC** | User-service issues OAuth2 bearer tokens (password grant for customers) and publishes `/.well-known/openid-configuration` + JWKS. Staff sign in through Entra ID. APIM `validate-jwt` runs at the edge and services re-validate. |
| **JWT** | RS256 with the private key only in user-service (Key Vault HSM) and the public key everywhere else. 15-minute access tokens. Rotating refresh tokens with **reuse detection** (reuse revokes the whole token family). Algorithm pinned; `aud`, `iss`, `typ`, `exp`, `jti` required. |
| **RBAC** | Roles: customer, agent, claims_adjuster, fraud_analyst, admin, service. Enforced by `require_roles` on every route plus object-level checks (`ensure_owner_or_staff`, returning 404 to non-owners). |
| **MFA** | TOTP enrolment/verification; the `amr` claim carries `otp`. Admin mutations, refunds, and high-value claim decisions require an MFA-backed token. |
| **Encryption at rest** | PostgreSQL storage encryption with CMK. Application-level field encryption for income, health declaration, and MFA secret. KYC numbers stored as an HMAC blind index plus last 4 characters. Blob storage uses infrastructure encryption. |
| **Encryption in transit** | TLS 1.2+ at Front Door and APIM, internal TLS ingress, `require_secure_transport=on` for PostgreSQL, private endpoints for all PaaS, HSTS. |
| **Secrets** | None in Git, images, or CI. Workload identity is used for Azure APIs and the Key Vault CSI driver for the rest. GitHub authenticates to Azure through OIDC federation. |
| **Audit logs** | Every privileged and AI decision is recorded in hash-chained, append-only `audit_logs` (DB trigger + revoked privileges) and streamed to Log Analytics. |
| **AI-specific** | Prompt-injection detection plus Content Safety Prompt Shields, XML delimiting, output guardrails, fraud scores never shown to customers, per-customer chat quota at APIM, fairness allow-list in risk scoring. |

### 11.1 OWASP Top 10 (2021) mapping
| Risk | Mitigation in InsureFlow |
|---|---|
| A01 Broken Access Control | RBAC dependencies, object-level ownership checks (BOLA tests), `/internal` blocked at APIM, NetworkPolicies, row-level security on the reporting replica |
| A02 Cryptographic Failures | Argon2id passwords, RS256, field encryption, TLS everywhere, HSM-backed keys |
| A03 Injection | SQLAlchemy bound parameters only, Pydantic validation, logic-less templates (no SSTI), HTML escaping in email, prompt-injection guard |
| A04 Insecure Design | Threat-modelled flows: idempotent payments, claim state machine, MFA step-up, free-look rules in code |
| A05 Security Misconfiguration | Docs/OpenAPI disabled in prod, RFC 7807 errors without stack traces, security headers, PSA "restricted", read-only root FS, dropped capabilities |
| A06 Vulnerable Components | Pinned dependencies, pip-audit, npm audit, Trivy on images, CodeQL, Dependabot |
| A07 Identification & Auth Failures | Lockout after 5 failures, uniform timing for unknown emails, MFA, refresh-token reuse detection, strong password policy |
| A08 Software & Data Integrity | cosign-signed images, SBOM + provenance, hash-chained audit log, transactional outbox |
| A09 Logging & Monitoring Failures | Structured logs with correlation IDs, App Insights traces, audit trail, AI telemetry, alerting |
| A10 SSRF | No user-supplied URLs are fetched server-side (blob URIs come from SAS uploads to our own account), egress restricted by NetworkPolicy |

---

## 12. Observability and Operations
- **Logs:** JSON lines carrying `correlation_id`, service, path, status, and duration. Tokens and PII are never logged. Collected by Container Insights.
- **Traces and metrics:** Azure Monitor OpenTelemetry distro (enabled by connection string), giving an end-to-end distributed trace across APIM → services → Service Bus.
- **AI telemetry:** every assistant turn stores intent, citations, guardrail report, groundedness, latency, token counts, model, and prompt version. These feed `/admin/ai-metrics`.
- **SLOs:** API availability 99.9%. p95 latency under 500 ms for CRUD and under 4 s for chat. Event propagation p95 under 5 s. Harness gates must be 100% green.
- **Alerts:** DLQ depth > 0, outbox lag > 60 s, 5xx rate > 1%, guardrail violation rate > 2%, circuit breaker open, Key Vault access denied.

## 13. Non-functional requirements
| NFR | Approach |
|---|---|
| Scalability | Stateless pods, HPA (CPU/memory), Service Bus buffering, async I/O, read replicas for reporting |
| Availability | 3 zones, PDBs, zone-redundant PostgreSQL/Service Bus/Storage, rolling updates with `maxUnavailable: 0` |
| Resilience | Timeouts, retries, circuit breakers, fallbacks, DLQ, idempotent consumers |
| Maintainability | Shared library, DDL generated from models, OpenAPI exported, contract-versioned events |
| Compliance (India) | DPDP Act: purpose limitation, consent, erasure on consent withdrawal, retention jobs. IRDAI: explainable decisions, rejection reasons, grievance path. PCI-DSS scope reduced to SAQ-A through tokenisation. |

## 14. Architecture Decision Records (summary)
| ADR | Decision | Alternatives considered |
|---|---|---|
| 001 | Python/FastAPI for all six services | Java/Spring for core services. Rejected: one language lowers cognitive load, and the AI ecosystem is Python-first. |
| 002 | Database-per-service on one Flexible Server | Server-per-service (cost) or shared schema (coupling) |
| 003 | Choreography + transactional outbox | Orchestration saga. Revisit if flows exceed about 5 steps. |
| 004 | Deterministic engines decide, LLM explains | LLM-ranked recommendations. Rejected: auditability and hallucination risk. |
| 005 | Hybrid retrieval + RRF | Vector-only. Rejected: weak on exact terms such as "co-payment" and product codes. |
| 006 | Harness as a CI gate with a fault-injected self-test | Manual evaluation. Rejected: not repeatable, and it doesn't stop regressions. |
| 007 | Workload identity + Key Vault CSI | Kubernetes secrets from CI. Rejected: secret sprawl. |
