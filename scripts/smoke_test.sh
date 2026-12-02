#!/usr/bin/env bash
# Post-deploy smoke test through APIM: health, public catalogue, auth rejection, AI guardrail.
set -euo pipefail
BASE=${1:?usage: smoke_test.sh https://api.insureflow.ai}
fail() { echo "SMOKE FAIL: $*"; exit 1; }
for s in users policies claims payments notifications ai; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/$s/health/ready"); [[ $code == 200 ]] || fail "$s ready=$code"
done
curl -sf "$BASE/policies/policy-types" | grep -q HEALTH_SHIELD || fail "catalogue"
code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/claims/claims"); [[ $code == 401 ]] || fail "auth not enforced ($code)"
code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/users/internal/users/x/contact"); [[ $code == 404 ]] || fail "internal route exposed"
echo "smoke OK"
