"""Export each service's OpenAPI 3.1 contract to docs/api/<service>.json (run in CI; diffed for breaking changes)."""
import json, os, subprocess, sys
SERVICES = ["user", "policy", "claims", "payment", "notification", "ai"]
code = "import json,sys; from app.main import app; json.dump(app.openapi(), sys.stdout, indent=1)"
for s in SERVICES:
    env = {**os.environ, "PYTHONPATH": f"services/{s}-service:libs/common", "ENVIRONMENT": "test"}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True).stdout
    spec = json.loads(out)
    open(f"docs/api/{s}-service.openapi.json", "w").write(json.dumps(spec, indent=1))
    paths = [f"{m.upper()} {p}" for p, ops in spec["paths"].items() for m in ops]
    print(f"{s}-service: {len(paths)} operations")
