# InsureFlow AI — Capstone Presentation (slide content + speaker notes)

*About 18 slides, roughly 20 minutes plus a 5-minute live demo. Images referenced are in `docs/diagrams` and `docs/screenshots`.*

---

### 1 · Title
**InsureFlow AI: trustworthy AI for insurance, on cloud-native microservices**
Capstone: AI Engineering & Cloud-Native Microservices · *[Your name] · [Date]*
> Notes: one-line hook: "Most AI demos stop at 'it answered'. This one proves *how well* it answers, on every commit."

### 2 · The problem
- Customers can't self-serve: claim status, renewals, and premiums go through call centres
- Fraud review is manual and slow
- GenAI is tempting, but in insurance a hallucinated waiting period is a **liability**
> Notes: frame both the business problem and the AI-trust problem.

### 3 · What I built
- 6 microservices · 2 portals · AI assistant · Azure landing zone · CI/CD
- **Context Engineering** + **RAG** + **Harness Engineering** as first-class components
- Running code: 43 service tests, an E2E journey, 25 AI quality gates (all green)

### 4 · Architecture
![architecture](diagrams/architecture.png)
> Notes: walk left to right. Edge (Front Door, APIM) → AKS (6 services, DB-per-service) → Service Bus / PostgreSQL / Blob / Azure OpenAI / AI Search. Mention zero-secret workload identity.

### 5 · Six services, clear ownership
| Service | Owns | Signature behaviour |
|---|---|---|
| User | users, roles, KYC | RS256 JWT, MFA step-up, refresh-token reuse detection |
| Policy | catalogue, policies | Pricing engine, free-look refunds, renewal NCB |
| Claims | claims, docs, events | State machine, magic-byte checks, duplicate-evidence detection |
| Payment | payments, invoices, ledger | Idempotency keys, GST invoices, exactly-once payout |
| Notification | notifications, templates | Idempotent fan-out, masked destinations |
| AI | recommendations, risk, conversations | Context Builder, RAG, guardrails |

### 6 · Events, not distributed transactions
Buy → `policy.created` → invoice → pay → `payment.completed` → activate → claim → `claim.approved` → payout → paid
- Transactional outbox + idempotent consumers + DLQ
> Notes: show sequence diagram 7.1 from the SDD.

### 7 · Principle: engines decide, the LLM explains
- Eligibility, pricing, risk, and fraud are deterministic and explainable
- GPT-4o writes the explanation, with mandatory citations
- Guardrails block unknown products, ungrounded numbers, invalid citations, PII
> Notes: this is the single most important design decision for regulated AI.

### 8 · Context Engineering
Intent → least-privilege sections → parallel fetch → purpose binding (health) → derive → redact → token budget → `_meta` provenance
```json
{"customer_profile":{}, "current_request":{}, "policy_context":{}, "claim_context":{}, "payment_context":{}, "_meta":{...}}
```
> Notes: "Context Engineering is mostly subtraction." Show that a claim-status question never sees income or health data.

### 9 · RAG
- 4 knowledge bases: Policy KB · FAQ · Claims Rulebook · Risk Guidelines
- Heading-aware chunks with contextual headers
- Hybrid BM25 + vector (text-embedding-3-large) + RRF + semantic ranker in Azure AI Search

### 10 · Live demo
1. Customer dashboard: AI recommendation with rationale (screenshot 02)
2. Assistant: "What premium is due?", "What is my claim status?" with citations (08)
3. File a claim: fast-tracked and paid automatically (04, 07)
4. Admin: claim review with AI fraud reasons (14)
5. AI Monitoring: harness gates and hallucination dashboard (12)
> Backup: screenshots in `docs/screenshots` if the live demo fails. Run `python scripts/run_local.py --seed`.

### 11 · Harness Engineering
Input Generator (5 personas × 20, 400 fraud claims, 59 chat scenarios) → Evaluation Engine → gates → dashboard + CI check
![harness](screenshots/15-harness-dashboard.png)

### 12 · Results
| Metric | Result | Gate |
|---|---|---|
| Recommendation top-1 | 100% | ≥ 90% |
| Risk band accuracy · fairness violations | 100% · 0 | ≥ 90% · 0 |
| Fraud precision / recall / AUC | 0.93 / 0.80 / 0.98 | ≥ .70 / ≥ .70 / ≥ .90 |
| Chat answer accuracy · hallucination rate | 98.2% · 0% | ≥ 90% · ≤ 2% |
| Context relevance | 94% | ≥ 70% |
| Injection block rate | 100% | 100% |
> Notes: be upfront that the chat numbers come from the offline gate; the `--llm azure` run validates the live model.

### 13 · Who evaluates the evaluator?
- Fault injection: fake products, altered numbers, fake citations in about 50% of answers
- Detector recall 100%, false-positive rate 0% (28 injected faults)

### 14 · The harness found real bugs
- Fraud precision 0.64 → Platt calibration on a held-out split → 0.93
- "co-payment" intent miss → fixed
- Groundedness metric penalised honest "no claims" answers → metric corrected

### 15 · Security
OAuth2/OIDC · RS256 JWT · RBAC + object-level authZ · MFA step-up · field encryption · TLS + private endpoints · hash-chained audit log · OWASP Top 10 mapping · AI guardrails

### 16 · DevOps
Build → Unit → Integration (PostgreSQL + E2E) → Security (CodeQL, bandit, pip-audit, Checkov) → **AI Harness gate** → Docker (SBOM) → Trivy → cosign → AKS dev → approval → live-model eval → prod with auto-rollback

### 17 · Roadmap
Trained fraud GBM on SIU outcomes · Document Intelligence for KYC/bills · multilingual assistant · k6 + Chaos Studio · agent co-pilot

### 18 · Takeaways
1. In regulated domains, **LLMs explain; code decides**
2. **Context is a security boundary**, not just a prompt
3. **If it isn't measured on every commit, it isn't AI engineering**

Q&A
