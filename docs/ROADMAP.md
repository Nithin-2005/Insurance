# InsureFlow AI — Implementation Roadmap

Team assumption: 1 architect, 4 backend, 2 frontend, 1 ML/AI engineer, 1 DevOps/SRE, 1 QA, product owner. Two-week sprints.

```mermaid
gantt
  title InsureFlow AI delivery plan
  dateFormat YYYY-MM-DD
  axisFormat %b
  section Phase 0 Foundations
  Landing zone (Bicep), AKS, ACR, KV, networking      :p0a, 2027-01-04, 3w
  Shared library, CI skeleton, coding standards        :p0b, 2027-01-04, 3w
  section Phase 1 Core platform (MVP)
  User + Policy services, auth, KYC                     :p1a, after p0a, 4w
  Payment + Notification services, outbox, Service Bus  :p1b, after p0a, 4w
  Customer portal (auth, dashboard, buy, pay)           :p1c, after p0b, 5w
  section Phase 2 Claims & admin
  Claims service, evidence, state machine               :p2a, after p1a, 4w
  Admin portal (users, KYC, products, claims, reports)  :p2b, after p1c, 4w
  section Phase 3 AI
  Knowledge bases + AI Search indexing                  :p3a, after p1b, 2w
  Context Builder + engines (reco, risk, fraud)         :p3b, after p3a, 4w
  Assistant (RAG, guardrails) + AI Monitoring page      :p3c, after p3b, 3w
  Evaluation harness + CI gate                          :p3d, after p3a, 4w
  section Phase 4 Hardening & launch
  Pen test, k6 load, Chaos Studio, DR drill             :p4a, after p3c, 3w
  Pilot (5% traffic), hypercare                         :p4b, after p4a, 3w
  section Phase 5 Scale
  Trained fraud model, Doc Intelligence, multilingual   :p5, after p4b, 8w
```

| Phase | Duration | Deliverables | Exit criteria |
|---|---|---|---|
| **0 Foundations** | 3 wks | Bicep landing zone, AKS baseline, CI/CD skeleton with OIDC, shared lib | Empty service deploys to dev through the pipeline; Checkov clean |
| **1 Core MVP** | 5 wks | User, Policy, Payment, Notification services; customer auth, dashboard, buy, pay | Customer can register → KYC → buy → pay in dev; E2E test green |
| **2 Claims & Admin** | 4 wks | Claims service; admin portal (users, KYC, products, claims, reporting) | Claim-to-payout journey; RBAC/MFA tests green |
| **3 AI** | 7 wks | KB + indexing, Context Builder, engines, assistant, guardrails, harness gate, AI monitoring | All harness gates green offline **and** with `--llm azure`; human review of 100 sampled conversations |
| **4 Hardening** | 6 wks | Pen test, load/soak/chaos, DR drill, runbooks, pilot rollout | SLOs met at 2× forecast peak; no open high-severity findings; pilot CSAT ≥ 4.2 |
| **5 Scale** | 8+ wks | GBM fraud model on SIU labels (Azure ML), Document Intelligence for KYC/bills, Hindi/Tamil assistant, agent co-pilot | Fraud recall +10 pts at equal precision; KYC auto-verification ≥ 70% |

## Risks and mitigations
| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| LLM answers drift after a model/version upgrade | Medium | High | Live-model harness before promotion; pinned deployment version; prompt versioning |
| Regulatory change (IRDAI/DPDP) | Medium | Medium | Rules in KB + config; purpose-bound context already in place |
| Event-consistency bugs | Low | High | Outbox, idempotent consumers, E2E tests, DLQ alerting |
| Azure OpenAI quota/latency | Medium | Medium | GlobalStandard deployment, APIM quota per customer, deterministic fallbacks |
| Team unfamiliar with AKS | Medium | Medium | Platform templates, golden-path docs, pairing in Phase 0 |
