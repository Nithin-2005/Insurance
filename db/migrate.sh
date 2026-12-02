#!/usr/bin/env bash
# Apply migrations to every service database. In CI/CD this runs as a Kubernetes Job
# (pre-deploy Helm hook) using the migration owner identity, never the runtime identity.
set -euo pipefail
export PGOPTIONS="-c client_min_messages=warning"
PSQL="psql -v ON_ERROR_STOP=1 -q ${PGCONN:-}"
declare -A DBS=([user]=users_db [policy]=policies_db [claims]=claims_db [payment]=payments_db [notification]=notifications_db [ai]=ai_db)
cd "$(dirname "$0")/migrations"
for svc in "${!DBS[@]}"; do
  db=${DBS[$svc]}
  echo "==> $db"
  $PSQL -d "$db" -f "${svc}_V1__schema.sql"
  $PSQL -d "$db" -f common_V2__hardening.sql
  $PSQL -d "$db" -f "${svc}_V3__indexes.sql"
done
echo "migrations applied"
