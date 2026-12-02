# InsureFlow AI — Deployment Guide

## A. Run locally

### A1. All-in-one (no Docker, about 1 minute)
Runs all six services in one process, each with its own SQLite DB, a shared in-memory event bus, and the built portal.
```bash
pip install -r services/ai-service/requirements.txt -e libs/common aiosqlite argon2-cffi pyotp email-validator python-multipart pyyaml
cd frontend && npm ci && npm run build && cd ..
python scripts/run_local.py --seed            # http://127.0.0.1:8080
#  customer: asha@demo.in  / Demo!Passw0rd2026
#  admin:    admin@demo.in / Admin!Passw0rd2026   (admin mutations require MFA - enrol via POST /users/mfa/setup)
```

### A2. Real topology (docker compose)
PostgreSQL 16, the Azure Service Bus **emulator**, six service containers, and the nginx-served portal.
```bash
docker compose up --build
# portal http://localhost:5173 · Swagger: http://localhost:8001/docs … :8006/docs
```

## B. Provision Azure (once per environment)

Prerequisites: Azure CLI ≥ 2.60, Bicep, kubectl, kubelogin, kustomize, an Entra group for AKS admins.

```bash
az group create -n rg-insureflow-prod -l centralindia
az deployment group create -g rg-insureflow-prod -f infra/bicep/main.bicep \
   -p env=prod aksAdminGroupObjectId=<group-object-id>
```
This creates the VNet (AKS, APIM, private-endpoint, and PostgreSQL subnets), AKS (workload identity, OIDC, Cilium, KV CSI, Defender, Azure Policy), ACR Premium, PostgreSQL Flexible Server 16 (zone-redundant, Entra-only) with 6 databases, Storage (no shared keys) and its containers, Service Bus Premium with topics and subscriptions, Azure OpenAI (gpt-4o, text-embedding-3-large), AI Search (semantic), Content Safety, APIM, Key Vault, Log Analytics, Application Insights, six user-assigned identities with federated credentials, and least-privilege role assignments.

> `main.bicep` shows the private-endpoint pattern for Key Vault. Repeat it for the other PaaS resources, plus private DNS zones, in `infra/bicep/modules/` before production. Azure Front Door + WAF sits in front of APIM and the static SPA and isn't included in this template yet.

### B1. Post-provision configuration
1. **Key Vault secrets:** `jwt-private-key` / `jwt-public-key` (RSA-2048 or ECDSA from a Key Vault key), `field-encryption-keys` (Fernet keys), `*-db-url` (asyncpg URLs using Entra tokens), `appinsights-connection-string`.
2. **Replace placeholders** in `infra/k8s` (`*_CLIENT_ID`, `KV_READER_CLIENT_ID`, `AZURE_TENANT_ID`) from the Bicep outputs `workloadIdentityClientIds`.
3. **Ingress controller:** install `ingress-nginx` with an internal load balancer and `ingressClassName: nginx-internal`, plus cert-manager with an internal CA issuer.
4. **APIM:** import `docs/api/*.openapi.json` as APIs with the path prefixes `/users`, `/policies`, `/claims`, `/payments`, `/notifications`, `/ai`, set the backend to the internal ingress, and apply `infra/apim/api-policy.xml`.
5. **Database migrations:** `kubectl apply -f infra/k8s/migrations-job.yaml` (or locally `PGCONN=... ./db/migrate.sh`).
6. **Knowledge base:** `python -m app.rag.indexer --kb knowledge-base` (also a nightly CronJob, and CI runs it when `knowledge-base/` changes).

## C. CI/CD (GitHub Actions)

`.github/workflows/ci-cd.yml`:

| Stage | Job | Gate |
|---|---|---|
| Build | `build` | ruff, compileall, frontend typecheck + build |
| Unit test | `unit-test` (matrix × 6) | pytest + coverage |
| Integration test | `integration-test` | migrations on PostgreSQL 16, service tests on PostgreSQL, E2E journey, OpenAPI diff |
| Security scan | `security-scan` | gitleaks, CodeQL, bandit, pip-audit, npm audit, Checkov, kubeconform |
| **AI quality** | `ai-harness` | `thresholds.yaml`; JUnit published as "AI quality gates" |
| Docker build | `docker` | multi-stage, SBOM + provenance, GHA cache |
| Container scan | `docker` | Trivy HIGH/CRITICAL = fail; SARIF upload |
| Push & sign | `docker` | cosign keyless |
| Deploy dev | `deploy-dev` | migrations Job → kustomize apply → rollout status → smoke test |
| Deploy prod | `deploy-prod` | GitHub environment approval → live-model harness (`--llm azure`) → rollout with auto-undo → smoke |

GitHub repository variables (not secrets): `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` (federated credential for `repo:<org>/insureflow-ai:environment:production`), `AOAI_ENDPOINT`.

## D. Manual deploy (break-glass)
```bash
az aks get-credentials -g rg-insureflow-prod -n aks-insureflow-prod && kubelogin convert-kubeconfig -l azurecli
cd infra/k8s/overlays/prod
for s in user policy claims payment notification ai; do
  kustomize edit set image insureflowacr.azurecr.io/$s-service=acrinsureflowprod.azurecr.io/$s-service:<sha>; done
kubectl apply -k . && kubectl -n insureflow get pods
./scripts/smoke_test.sh https://api.insureflow.ai
```

## E. Operations runbook
| Situation | Action |
|---|---|
| Rollback | `kubectl -n insureflow rollout undo deploy/<svc>` (schema changes are additive, expand/contract) |
| DLQ messages | Inspect in Service Bus Explorer → fix the consumer → resubmit (consumers are idempotent) |
| Outbox lag alert | Check service DB connectivity and relay logs (`outbox relay error`) |
| Harness gate failed | Open `ai-harness-report/dashboard.html` → Failed scenarios → fix or justify a threshold change through CODEOWNERS |
| Key rotation | Add a new Fernet key first in `field-encryption-keys`. Publish the new JWKS `kid` before switching the signing key. |
| Region outage | Restore PostgreSQL geo-backup in the paired region, redeploy with Bicep `location` override, switch Front Door origin |
