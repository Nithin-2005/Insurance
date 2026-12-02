# InsureFlow AI

**Enterprise insurance management platform: 6 microservices · Context Engineering · RAG · AI Evaluation Harness · Azure cloud-native**

Customers buy policies, pay premiums, file and track claims, and chat with an AI assistant grounded in their own data and policy documents. Admins manage users and KYC, products, claims and fraud, reporting, and AI quality.

![architecture](docs/diagrams/architecture.png)

## What's inside
| Path | Contents |
|---|---|
| `services/` | User, Policy, Claims, Payment, Notification, AI Recommendation (FastAPI, async SQLAlchemy, PostgreSQL) |
| `libs/common/` | Shared security (RS256 JWT, RBAC, MFA), events/outbox, audit chain, field encryption, resilient HTTP |
| `services/ai-service/app/context` · `rag` · `engines` · `guardrails.py` | Context Builder, hybrid RAG, recommendation/risk/fraud engines, guardrails |
| `knowledge-base/` | Policy KB, FAQ, Claims Rulebook, Risk Guidelines (RAG sources) |
| `harness/` | AI Evaluation Harness: persona generator, fraud set, chat suites, fault injection, gates, dashboard |
| `frontend/` | React + TypeScript + MUI + Redux Toolkit customer and admin portals |
| `db/` | PostgreSQL DDL (V1 generated from models, V2 hardening, V3 workload indexes), migrate script |
| `infra/` | Bicep landing zone, Kubernetes (kustomize base + dev/prod), APIM policy, Service Bus emulator config |
| `.github/workflows/ci-cd.yml` | Build → unit → integration → security → AI harness → docker → scan → deploy AKS |
| `docs/` | **SDD**, Case Study, Presentation, Deployment Guide, Test Plan, Roadmap, OpenAPI contracts, screenshots |
| `reports/` | Latest harness run: `dashboard.html`, `results.json`, `junit.xml` |

## Quick start (no Docker)
```bash
pip install -r services/ai-service/requirements.txt -e libs/common aiosqlite argon2-cffi pyotp email-validator python-multipart pyyaml
(cd frontend && npm ci && npm run build)
python scripts/run_local.py --seed      # → http://127.0.0.1:8080
# customer asha@demo.in / Demo!Passw0rd2026 · admin admin@demo.in / Admin!Passw0rd2026
```
Full topology: `docker compose up --build`. Azure: see `docs/DEPLOYMENT_GUIDE.md`.

## Verify
```bash
for s in user policy claims payment notification ai; do (cd services/$s-service && PYTHONPATH=.:../../libs/common python -m pytest -q); done
(cd tests && python -m pytest -q e2e)
(cd harness && PYTHONPATH=.:../services/ai-service:../libs/common python -m insureflow_harness --out ../reports)
```

## Verification status
| Verified in the build environment | Defined but not executed here |
|---|---|
| 43 service tests on SQLite **and** PostgreSQL 16 · migrations V1–V3 on PostgreSQL 16 · cross-service E2E journey · harness (all 25 gates) + 5 evaluator tests · frontend `tsc` + production build · 14 UI pages exercised in headless Chrome | Docker image builds · Bicep deployment · AKS manifests applied (YAML-parsed only) · GitHub Actions run · Azure OpenAI / AI Search / Service Bus adapters (the offline gate uses the deterministic MockLLM and local hybrid retriever) |
