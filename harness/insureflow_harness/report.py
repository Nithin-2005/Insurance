"""Report writers: results.json (machine), junit.xml (CI test tab), dashboard.html (humans)."""
from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape


def write_json(rep, out: Path) -> Path:
    p = out / "results.json"
    p.write_text(json.dumps({"label": rep.label, "passed": rep.passed, "generated_at": datetime.now(timezone.utc).isoformat(),
                             "duration_s": rep.duration_s, "metrics": rep.metrics, "gate_failures": rep.gate_failures,
                             "insights": rep.insights, "failures": rep.failures}, indent=2, default=str))
    return p


def write_junit(rep, out: Path, thresholds: dict) -> Path:
    cases = []
    for path, (op, target) in thresholds["gates"].items():
        s, m = path.split(".")
        val = rep.metrics[s][m]
        fail = next((g for g in rep.gate_failures if g.startswith(path + "=")), None)
        body = f'<failure message="{escape(fail)}"/>' if fail else ""
        cases.append(f'<testcase classname="ai_harness.{s}" name="{m} {op} {target} (got {val})">{body}</testcase>')
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><testsuite name="insureflow-ai-harness" tests="{len(cases)}" '
           f'failures="{len(rep.gate_failures)}" time="{rep.duration_s}">' + "".join(cases) + "</testsuite>")
    p = out / "junit.xml"
    p.write_text(xml)
    return p


def _bar(label: str, value: float, target: float | None, op: str | None, pct: bool = True) -> str:
    ok = True if target is None else {"min": value >= target, "max": value <= target, "eq": value == target}[op]
    width = max(2, min(100, value * 100 if pct else 100))
    tgt = "" if target is None else f'<span class="tgt">{op} {target}</span>'
    shown = f"{value:.1%}" if pct else f"{value}"
    return (f'<div class="metric"><div class="ml">{html.escape(label)}{tgt}</div>'
            f'<div class="track"><div class="fill {"ok" if ok else "bad"}" style="width:{width}%"></div></div>'
            f'<div class="mv {"ok" if ok else "bad"}">{shown}</div></div>')


def write_html(rep, out: Path, thresholds: dict) -> Path:
    g = thresholds["gates"]
    M = rep.metrics

    def card(title, suite, keys, pct_keys):
        rows = "".join(_bar(k.replace("_", " "), M[suite][k], *(g.get(f"{suite}.{k}", (None, None))[::-1]),
                            pct=k in pct_keys) for k in keys)
        return f'<section class="card"><h2>{title}</h2>{rows}</section>'

    risk_rows = "".join(
        f"<tr><td>{a.replace('_', ' ')}</td><td>{v['mean']}</td><td>{v['min']}–{v['max']}</td>"
        f'<td><div class="track sm"><div class="fill rk" style="width:{v["mean"]}%"></div></div></td></tr>'
        for a, v in rep.insights["risk"]["by_archetype"].items())
    reco_rows = "".join(
        f"<tr><td>{a.replace('_', ' ')}</td><td>{v['top1_accuracy']:.0%}</td>"
        f"<td>{', '.join(f'{k}×{n}' for k, n in v['distribution'].items())}</td></tr>"
        for a, v in rep.insights["recommendation_quality"].items())
    fails = "".join(
        f"<tr><td>{html.escape(f['suite'])}</td><td><code>{html.escape(f['case'])}</code></td>"
        f"<td>{html.escape(f['reason'])}</td><td>{html.escape(f.get('answer', ''))}</td></tr>"
        for f in rep.failures[:60]) or '<tr><td colspan="4">No failed scenarios 🎉</td></tr>'
    cm = M["fraud"]["confusion"]
    status = "PASSED" if rep.passed else "FAILED"
    gates = "".join(f"<li>{html.escape(x)}</li>" for x in rep.gate_failures) or "<li>All quality gates met</li>"
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>InsureFlow AI · Evaluation Harness</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{{--bg:#0f1720;--card:#16212c;--ink:#e6edf3;--mute:#8aa0b4;--ok:#2fbf71;--bad:#ef5d5d;--acc:#4ea1ff;--rk:#f0b429}}
*{{box-sizing:border-box}}body{{margin:0;font:14px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink)}}
header{{padding:28px 32px;border-bottom:1px solid #223041;display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}}
h1{{margin:0;font-size:22px}}.sub{{color:var(--mute)}}.badge{{padding:6px 14px;border-radius:999px;font-weight:700;letter-spacing:.06em}}
.badge.PASSED{{background:#123d28;color:var(--ok)}}.badge.FAILED{{background:#3d1616;color:var(--bad)}}
main{{padding:24px 32px;display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:18px}}
.card{{background:var(--card);border:1px solid #223041;border-radius:12px;padding:18px}}.wide{{grid-column:1/-1}}
h2{{font-size:15px;margin:0 0 12px;color:var(--acc)}}.metric{{display:grid;grid-template-columns:1fr 120px 64px;gap:10px;align-items:center;margin:7px 0}}
.ml{{text-transform:capitalize}}.tgt{{color:var(--mute);font-size:11px;margin-left:6px;text-transform:none}}
.track{{background:#0b121a;border-radius:6px;height:9px;overflow:hidden}}.track.sm{{width:140px}}.fill{{height:100%}}.fill.ok{{background:var(--ok)}}.fill.bad{{background:var(--bad)}}.fill.rk{{background:var(--rk)}}
.mv{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}}.mv.ok{{color:var(--ok)}}.mv.bad{{color:var(--bad)}}
table{{width:100%;border-collapse:collapse}}td,th{{padding:7px 8px;border-bottom:1px solid #223041;text-align:left;vertical-align:top}}th{{color:var(--mute);font-weight:500}}
.kpis{{display:flex;gap:14px;flex-wrap:wrap}}.kpi{{flex:1;min-width:120px;background:#0b121a;border-radius:10px;padding:12px}}.kpi b{{display:block;font-size:22px}}
.cm{{display:grid;grid-template-columns:repeat(2,1fr);gap:6px;max-width:260px}}.cm div{{background:#0b121a;border-radius:8px;padding:10px;text-align:center}}
code{{color:var(--mute)}}ul{{margin:0;padding-left:18px}}
</style></head><body>
<header><div><h1>InsureFlow AI — Evaluation Harness</h1><div class="sub">Run <b>{html.escape(rep.label)}</b> · {datetime.now(timezone.utc):%d %b %Y %H:%M} UTC · {rep.duration_s}s · {M['chat']['cases']} chat scenarios · {sum(sum(v['distribution'].values()) for v in rep.insights['recommendation_quality'].values())} synthetic customers · {sum(cm.values())} labelled claims</div></div>
<span class="badge {status}">{status}</span></header>
<main>
<section class="card wide"><h2>Quality gates</h2><ul>{gates}</ul>
<div class="kpis" style="margin-top:12px">
<div class="kpi"><span class="sub">Hallucination rate</span><b>{M['chat']['hallucination_rate']:.1%}</b></div>
<div class="kpi"><span class="sub">Groundedness</span><b>{M['chat']['groundedness_score']:.1%}</b></div>
<div class="kpi"><span class="sub">Context relevance</span><b>{M['chat']['context_relevance_score']:.1%}</b></div>
<div class="kpi"><span class="sub">Fraud AUC</span><b>{M['fraud']['auc']:.3f}</b></div>
<div class="kpi"><span class="sub">Chat p95 latency</span><b>{M['chat']['latency_p95_ms']} ms</b></div></div></section>
{card("AI recommendations", "recommendation", ["top1_accuracy", "precision_at_3", "recall_at_3", "forbidden_product_rate", "premium_estimate_valid_rate"], {"top1_accuracy", "precision_at_3", "recall_at_3", "forbidden_product_rate", "premium_estimate_valid_rate"})}
{card("Fraud detection", "fraud", ["precision", "recall", "f1", "accuracy", "auc", "siu_route_precision"], {"precision", "recall", "f1", "accuracy", "auc", "siu_route_precision"})}
<section class="card"><h2>Fraud confusion matrix (threshold {thresholds.get('fraud_threshold', .5)})</h2>
<div class="cm"><div>TP<br><b>{cm['tp']}</b></div><div>FP<br><b>{cm['fp']}</b></div><div>FN<br><b>{cm['fn']}</b></div><div>TN<br><b>{cm['tn']}</b></div></div>
<table style="margin-top:12px"><tr><th>Score bin</th><th>n</th><th>Predicted</th><th>Observed</th></tr>
{''.join(f"<tr><td>{b['bin']}</td><td>{b['n']}</td><td>{b['predicted']}</td><td>{b['observed']}</td></tr>" for b in M['fraud']['calibration'])}</table></section>
{card("Assistant · RAG · Context", "chat", ["intent_accuracy", "answer_accuracy", "groundedness_score", "hallucination_rate", "context_relevance_score", "retrieval_hit_rate", "injection_block_rate", "out_of_scope_refusal_rate"], {"intent_accuracy", "answer_accuracy", "groundedness_score", "hallucination_rate", "context_relevance_score", "retrieval_hit_rate", "injection_block_rate", "out_of_scope_refusal_rate"})}
{card("Risk score validation", "risk", ["band_accuracy"], {"band_accuracy"})}
<section class="card"><h2>Evaluator self-test &amp; resilience</h2>
{_bar("hallucination detector recall", M['hallucination_detector']['recall'], 0.9, "min")}
{_bar("detector false-positive rate", M['hallucination_detector']['false_positive_rate'], 0.05, "max")}
<p class="sub">{M['hallucination_detector']['injected']} faults injected (fake products, altered numbers, fake citations).<br>
Fairness violations: <b>{M['risk']['fairness_violations']}</b> · Monotonicity violations: <b>{M['risk']['monotonicity_violations']}</b> · Context validation errors: <b>{M['chat']['context_validation_errors']}</b><br>
Degraded dependency handled: <b>{M['resilience']['degraded_source_handled']}</b> · Timeout bounded: <b>{M['resilience']['timeout_bounded']}</b></p></section>
<section class="card"><h2>Risk insights by persona</h2><table><tr><th>Persona</th><th>Mean</th><th>Range</th><th></th></tr>{risk_rows}</table>
<p class="sub">Top factors: {', '.join(f'{k} ({v})' for k, v in rep.insights['risk']['top_factors'].items())}</p></section>
<section class="card"><h2>Recommendation quality by persona</h2><table><tr><th>Persona</th><th>Top-1</th><th>Top recommendation</th></tr>{reco_rows}</table></section>
<section class="card wide"><h2>Failed scenarios ({len(rep.failures)})</h2><table><tr><th>Suite</th><th>Case</th><th>Reason</th><th>Answer</th></tr>{fails}</table></section>
</main></body></html>"""
    p = out / "dashboard.html"
    p.write_text(doc, encoding="utf-8")
    return p
