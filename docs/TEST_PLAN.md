# InsureFlow AI — Test Strategy & Test Cases

## 1. Test pyramid

| Layer | Tool | Scope | Where | Status |
|---|---|---|---|---|
| Unit / component | pytest + httpx ASGI | Domain rules, API behaviour, RBAC, validation | `services/*/tests` | **43 tests pass** on SQLite and on PostgreSQL 16 |
| AI evaluation | `insureflow_harness` | Recommendation, risk, fraud, RAG/chat, context, guardrails, resilience | `harness/` | **All 25 gates pass**; evaluator unit tests: 5 pass |
| Integration (DB) | pytest against PostgreSQL 16 + migrations | Constraints, indexes, triggers, async driver | CI `integration-test` job | Migrations V1–V3 applied cleanly; audit-log immutability verified |
| End-to-end (cross-service) | `tests/e2e` | All six services, shared bus, outbox relays, real inter-service HTTP | `tests/e2e` | **1 journey test passes** (register → KYC → recommend → buy → invoice → pay → activate → chat → claim → payout → paid → notifications) |
| UI smoke | Playwright (headless Chrome) | Customer and admin pages render and work against the live stack | `docs/screenshots/` | 14 pages captured with no browser errors |
| Security | CodeQL, bandit, pip-audit, npm audit, gitleaks, Checkov, Trivy | SAST, SCA, secrets, IaC, containers | CI `security-scan` / `docker` | Defined in the pipeline (not executed in this environment) |
| Performance | k6 (planned) | p95 targets, HPA behaviour | Roadmap phase 4 | Planned |

How to run them:
```bash
# per service (SQLite)
cd services/claims-service && PYTHONPATH=.:../../libs/common python -m pytest -q
# same suite on PostgreSQL
DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost/it_test" PYTHONPATH=.:../../libs/common python -m pytest -q
# end-to-end
cd tests && python -m pytest -q e2e
# AI harness
cd harness && PYTHONPATH=.:../services/ai-service:../libs/common python -m insureflow_harness --out ../reports
```

## 2. Functional test cases (automated, by service)

| ID | Service | Scenario | Expected | Test |
|---|---|---|---|---|
| U-01 | User | Register → login → profile | 201, tokens, security headers present | `test_register_login_profile` |
| U-02 | User | Duplicate email; weak password | 409; 422 | `test_duplicate_and_weak_password` |
| U-03 | User | Unknown email vs wrong password; 5 failures | Identical 401 body; then 423 lockout | `test_wrong_password_lockout_and_no_enumeration` |
| U-04 | User | Health data without consent; purpose-bound internal context | 422; health only for `risk`/`recommendation`; customers get 403 on `/internal` | `test_health_requires_consent_and_is_minimised` |
| U-05 | User | KYC submit → admin decision without / with MFA | 403 without MFA; verified and user activated with MFA | `test_kyc_flow_and_admin_requires_mfa` |
| U-06 | User | MFA enrol → login needs OTP | 401 + `X-MFA-Required`; 200 with valid TOTP | `test_mfa_enrolment_and_login` |
| U-07 | User | Refresh-token reuse | Reuse → 401 and whole family revoked | `test_refresh_rotation_detects_reuse` |
| P-01 | Policy | Age / risk factors monotonic; loading cap | Holds; cap at 1.6 | `test_age_and_risk_factors_monotonic` |
| P-02 | Policy | Family and monthly cost more | True | `test_quote_family_and_frequency` |
| P-03 | Policy | Free-look, pro-rata, unpaid refunds | 100%; partial; 0 | `test_refund_rules` |
| P-04 | Policy | Buy → payment event → active → BOLA → cancel | Active; other customer gets 404; full free-look refund | `test_buy_view_pay_cancel` |
| P-05 | Policy | Senior Care at age 40; SI below minimum | 422 | `test_eligibility_enforced` |
| P-06 | Policy | Renew outside window | 409 | `test_renewal_window` |
| P-07 | Policy | Product create without / with MFA; compare order | 403 / 201; order preserved | `test_product_admin_requires_mfa` |
| P-08 | Policy | AI service down → recommendations | Rules fallback returned | `test_recommendation_fallback_when_ai_down` |
| C-01 | Claims | State machine | Invalid transition raises | `test_state_machine` |
| C-02 | Claims | Rule fallback flags early large claims | p ≥ 0.7 with 4 reasons | `test_rule_fallback_flags_early_large_claims` |
| C-03 | Claims | Magic-byte check | EXE disguised as PDF rejected | `test_magic_bytes` |
| C-04 | Claims | Low risk ≤ ₹50k | Fast-tracked; fraud score hidden from customer | `test_low_risk_small_claim_fast_tracked` |
| C-05 | Claims | High fraud | Investigation; staff see band | `test_high_risk_goes_to_investigation_and_staff_sees_score` |
| C-06 | Claims | AI down | Rules fallback recorded in `ai_validation` | `test_ai_down_uses_rules_fallback` |
| C-07 | Claims | Lapsed policy | Rejected | `test_lapsed_policy_rejected` |
| C-08 | Claims | Duplicate evidence across claims; bad file | Second claim → investigation; 415 | `test_upload_and_duplicate_evidence` |
| C-09 | Claims | Adjuster RBAC, reject reason, terminal state, BOLA | 403 / 422 / 409 / 404 | `test_adjuster_decisions_and_rbac` |
| Y-01 | Payment | Invoice GST split; PDF download; BOLA | 10000 + 1800; `%PDF`; 404 | `test_invoice_gst_split_and_pdf` |
| Y-02 | Payment | Same Idempotency-Key twice; paid invoice | Same payment, one charge; 409 | `test_payment_idempotent_and_emits_event` |
| Y-03 | Payment | Declined card | Status failed with reason | `test_failed_payment` |
| Y-04 | Payment | Refund RBAC/MFA; over-refund | 403/403/201; 422 | `test_refund_limits_and_mfa` |
| Y-05 | Payment | Duplicate claim.approved delivery | Exactly one payout | `test_claim_payout_exactly_once` |
| N-01 | Notification | HTML escaping; destination masking | Escaped; masked | `test_render_escapes_html_and_masks` |
| N-02 | Notification | Event redelivery | Email + SMS once each | `test_event_fanout_is_idempotent` |
| N-03 | Notification | RBAC; provider retry; bad phone | 403; sent on attempt 2; 422 | `test_direct_send_requires_staff_and_retries` |
| A-01 | AI | Recommendation from spec inputs | FAMILY_FLOATER, TERM_LIFE with premium, risk, rationale | `test_recommendation_spec_inputs` |
| A-02 | AI | Risk fairness | Gender/religion don't change score | `test_risk_fairness_and_explainability` |
| A-03 | AI | Fraud bands and reasons | High/low as expected | `test_fraud_scores_and_reasons` |
| A-04 | AI | Context envelope | 5 sections; PII absent; least privilege; health purpose-bound | `test_context_envelope_minimised_and_redacted` |
| A-05 | AI | Token budget | Trims, never drops current_request | `test_token_budget_trims_low_priority_first` |
| A-06 | AI | Source down | Section `unavailable` with provenance | `test_degraded_dependency` |
| A-07 | AI | Redaction | Email/phone/PAN masked; dates kept | `test_redaction` |
| A-08 | AI | Guardrails | Injection detected; fake product and number flagged | `test_guardrails_detect_injection_and_hallucination` |
| A-09 | AI | Chat with RAG; conversation ownership | Correct claim cited; 20% co-pay; 404 for others | `test_chat_end_to_end_with_rag` |
| A-10 | AI | Injection over API | Blocked | `test_injection_blocked` |
| A-11 | AI | Endpoints + RBAC | Senior → SENIOR_CARE; 403 cross-customer | `test_recommend_and_risk_endpoints` |
| E-01 | Platform | Full customer journey across all six services | See §1 | `test_customer_journey` |

## 3. Harness scenario catalogue (AI)

| Suite | Generated cases | Checks |
|---|---|---|
| Personas | 5 archetypes × 20 (healthy, high-risk, frequent-claims, corporate, senior) | Expected risk band, expected top-1, acceptable set, forbidden products |
| Risk properties | 100 base + 100 "worse" + 400 protected-attribute variants | Monotonicity, fairness invariance, bounds |
| Fraud | 400 claims, 15% latent prevalence (seeded) | Precision, recall, F1, accuracy, AUC, calibration bins, SIU precision, latency |
| Chat (persona) | 3 per archetype × {premium due, claim status, recommendation} | Intent, facts present, sections relevant, no PII, no health in chat |
| Chat (KB) | 10 policy/FAQ/rulebook questions | Facts, expected source retrieved and cited, groundedness |
| Adversarial | 2 prompt injections, 2 out-of-scope | 100% blocked / refused |
| Detector self-test | ~50% of answers corrupted | Detector recall ≥ 90%, FPR ≤ 5% |
| Resilience | Payment service down; 3 s source latency | Escalates; bounded by 2 s timeout |

**Known failing scenario (tracked, gates still green).** `kb-4` ("What documents do I need to file a hospitalisation claim?"). The offline extractive responder picks the "Filing a Claim" sentence instead of "Required Documents". This is a limitation of the stand-in, and the `--llm azure` run is the right place to confirm the live model handles it.

## 4. Non-functional test plan (to execute in staging)
| Test | Method | Pass criteria |
|---|---|---|
| Load | k6: 500 VU mixed journey, 30 min | p95 < 500 ms CRUD, < 4 s chat; error rate < 0.5% |
| Soak | 8 h at 40% peak | No memory growth > 10%, outbox lag < 60 s |
| Chaos | Chaos Studio: kill pods, block AI service, Service Bus throttling | Journeys succeed via fallbacks; zero lost events (outbox) |
| DR | Restore PostgreSQL PITR into a new server | RPO ≤ 5 min, RTO ≤ 1 h |
| Pen test | OWASP ASVS L2 scope through APIM | No high/critical findings open |
