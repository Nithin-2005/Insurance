# Case Study — InsureFlow AI

*Building a trustworthy, AI-assisted insurance platform on cloud-native microservices*

## 1. Context
Mid-sized Indian insurers typically run policy administration, claims, and billing as separate systems joined by batch jobs and call centres. Customers can't see claim status, renewals lapse because reminders arrive late, and fraud review is manual and slow. Generative AI looks like the obvious fix, but insurance is regulated and high-stakes. A chatbot that invents a waiting period or recommends a product the customer isn't eligible for creates regulatory and financial liability.

**InsureFlow AI** is a capstone reference implementation that addresses both problems: a modern self-service platform, plus an AI layer engineered to be **grounded, private, explainable, and measurable**.

## 2. Problem statement
1. Give customers end-to-end digital self-service: buy, pay, renew, claim, and track.
2. Give operations staff a single admin console for KYC, products, claims, and fraud.
3. Add AI (recommendations, risk, fraud, an assistant) **without** hallucinations, privacy leaks, or unexplainable decisions.
4. Run on Azure with enterprise security and fully automated delivery.

## 3. Solution overview
- **6 microservices** (User, Policy, Claims, Payment, Notification, AI), each with its own PostgreSQL database, communicating through Service Bus events (transactional outbox) and resilient HTTP.
- **React portals** for customers and admins (TypeScript, MUI, Redux Toolkit).
- **AI service** combining deterministic engines (eligibility/pricing, scorecard risk, calibrated fraud model) with an Azure OpenAI assistant that uses **Context Engineering** and **hybrid RAG** over four knowledge bases.
- **AI Evaluation Harness** that runs on every PR and blocks deployment when quality regresses.
- **Azure landing zone in Bicep**: AKS, APIM, PostgreSQL Flexible Server, Service Bus, Key Vault, Blob, Azure OpenAI, AI Search, and Monitor, all on private networking and workload identity.

## 4. Key design decisions and why

| Challenge | Decision | Effect |
|---|---|---|
| LLMs hallucinate products and prices | **Engines decide, LLM explains.** Recommendations are ranked by code (eligibility → need fit → affordability-sized sum insured → risk-adjusted premium). The LLM only phrases the rationale, and output guardrails block unknown products, ungrounded numbers, and invalid citations. | 0 forbidden or hallucinated products across 100 synthetic customers |
| Prompts that include "everything about the customer" leak data and dilute relevance | **Least-privilege Context Builder.** Intent selects sections, the four owning services are queried in parallel, health data is purpose-bound and consent-gated, PII is redacted, a token budget is enforced, and provenance is recorded. | 0 context-validation errors (PII, health, budget, provenance); context relevance 94% |
| "It worked in the demo" is not evidence | **Harness Engineering.** Labelled personas, a latent-label fraud set, KB and adversarial chat suites, quality gates in CI, and a fault-injection self-test that measures whether the hallucination detector itself works. | 25 gates; detector recall 100% on 28 injected faults |
| Distributed workflows without distributed transactions | **Transactional outbox + idempotent consumers** (unique idempotency key, `UNIQUE(claim_id)` payouts, `(event, channel)` notifications) | Duplicate deliveries tested; exactly-once effects |
| Dependencies fail | Timeouts, circuit breakers, rule-based fallbacks, `unavailable` context sections with human hand-off | Claims and recommendations keep working with the AI service down |
| Regulated decisions | Explainable scorecard (factor points), fairness allow-list (gender, religion, etc. never read), model versions stored, fraud is advisory only, rejection reasons mandatory, hash-chained audit log | 0 fairness and 0 monotonicity violations on property tests |

## 5. What the harness caught
Writing the harness *before* tuning paid off immediately. The first run failed three gates:

1. **Fraud precision 0.64 (gate 0.70).** The calibration table showed the model predicting about 0.30 where the observed fraud rate was about 0.02. *Fix:* Platt scaling fitted on a **held-out calibration split** (a separate seed from the evaluation set). Precision rose to **0.93** with recall **0.80** and AUC **0.98**.
2. **Intent accuracy 94.5%.** "co-payment" didn't match the `co-pay` rule because of a word boundary, and risk-scoring questions were classed out of scope. *Fix:* rules and vocabulary updated, now at 100%.
3. **Groundedness 0.69.** The metric penalised correct "you have no claims" answers because they contain no evidence tokens. *Fix:* groundedness now scores only *factual* sentences, and absence or hand-off statements are validated by answer accuracy instead. That fixed the metric rather than gaming it.

One known failing scenario stays visible on the dashboard rather than being hidden. That's intentional: the harness reports failed scenarios even when the aggregate gates pass.

## 6. Results (latest run)
| Area | Outcome |
|---|---|
| Functional | 43 service tests pass on SQLite **and** PostgreSQL 16. A cross-service E2E journey (buy → pay → claim → payout → notify → chat) passes. |
| AI quality | Recommendation top-1 100% · risk band accuracy 100% · fraud P/R/AUC 0.93/0.80/0.98 · chat answer accuracy 98.2% · hallucination rate 0% · injection block 100% |
| UI | 14 customer and admin pages verified in headless Chrome against the live stack |
| Security | RS256 + refresh reuse detection, MFA step-up, RBAC + object-level checks, field encryption, append-only audit, OWASP Top 10 mapped |

> The chat metrics come from the deterministic offline gate. Production readiness requires the `--llm azure` run against GPT-4o, which the pipeline runs before every production promotion.

## 7. Lessons learned
- **Context Engineering is mostly subtraction.** The biggest gains came from *not* sending data: intent-scoped sections, derived facts instead of raw rows, and redaction.
- **Evaluate the evaluator.** Without the fault-injection self-test, a silently broken detector would have reported a 0% hallucination rate forever.
- **Put business invariants in the database too.** `CHECK total = subtotal + tax`, `UNIQUE(idempotency_key)`, and append-only triggers catch whole classes of bugs that application tests miss.
- **Microservices need a "run everything" mode.** The single-process local runner made end-to-end testing and UI verification practical without a cluster.

## 8. Next steps
See `ROADMAP.md`: live-model nightly evaluation with LLM-as-judge, a trained gradient-boosted fraud model on SIU outcomes, Document Intelligence for KYC and bills, multilingual assistant (Hindi/Tamil), and k6/Chaos Studio validation in staging.
