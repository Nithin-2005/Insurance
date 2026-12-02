"""CLI:  python -m insureflow_harness --out reports [--n 20] [--seed 42] [--publish URL]

Exit code 1 when any quality gate fails -> CI blocks the deployment."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import yaml

from .report import write_html, write_json, write_junit
from .runner import run

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser(prog="insureflow_harness")
    ap.add_argument("--out", default="reports")
    ap.add_argument("--thresholds", default=str(ROOT / "harness" / "thresholds.yaml"))
    ap.add_argument("--kb", default=str(ROOT / "knowledge-base"))
    ap.add_argument("--n", type=int, default=20, help="synthetic customers per archetype")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--label", default=os.getenv("GITHUB_SHA", "local")[:12])
    ap.add_argument("--llm", choices=["mock", "azure"], default="mock",
                    help="mock = deterministic PR gate; azure = evaluate the live Azure OpenAI deployment")
    ap.add_argument("--publish", help="AI service base URL; POSTs results to /admin/eval-runs")
    a = ap.parse_args()
    thresholds = yaml.safe_load(Path(a.thresholds).read_text())
    rep = asyncio.run(run(a.kb, thresholds, n_per_archetype=a.n, seed=a.seed, label=a.label, llm=a.llm))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for p in (write_json(rep, out), write_junit(rep, out, thresholds), write_html(rep, out, thresholds)):
        print(f"wrote {p}")
    summary = {s: {k: v for k, v in m.items() if not isinstance(v, (list, dict))} for s, m in rep.metrics.items()}
    print(json.dumps(summary, indent=2))
    print("\nGATES:", "PASSED" if rep.passed else "FAILED")
    for g in rep.gate_failures:
        print("  ✗", g)
    if a.publish:  # pragma: no cover
        import httpx
        httpx.post(f"{a.publish}/admin/eval-runs", headers={"Authorization": f"Bearer {os.environ['EVAL_TOKEN']}"},
                   json={"run_label": rep.label, "git_sha": os.getenv("GITHUB_SHA"), "passed": rep.passed,
                         "metrics": summary, "failures": rep.failures[:200]}, timeout=10).raise_for_status()
    return 0 if rep.passed else 1


if __name__ == "__main__":
    sys.exit(main())
