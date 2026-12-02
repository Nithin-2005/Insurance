"""Harness runner: executes suites, computes metrics, applies quality gates."""
from __future__ import annotations

import copy
import math
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from app.context.builder import ContextBuilder
from app.context.sources import StaticDataSource
from app.engines import fraud, risk
from app.llm.client import MockLLM
from app.orchestrator import Assistant
from app.rag.kb import load_kb
from app.rag.retriever import LocalHybridRetriever

from . import evaluators as ev
from .datasets import chat_cases, fraud_dataset
from .faults import FaultInjectingLLM
from .personas import generate


@dataclass
class RunReport:
    label: str
    metrics: dict = field(default_factory=dict)
    failures: list[dict] = field(default_factory=list)          # failed scenarios
    gate_failures: list[str] = field(default_factory=list)      # thresholds breached
    insights: dict = field(default_factory=dict)
    duration_s: float = 0.0

    @property
    def passed(self) -> bool:
        return not self.gate_failures


_LLM_FACTORY = MockLLM


def _assistant(worlds, kb_path, llm=None, **src_kw) -> Assistant:
    return Assistant(ContextBuilder(StaticDataSource(worlds, **src_kw), token_budget=2500),
                     LocalHybridRetriever(load_kb(kb_path)), llm or _LLM_FACTORY())


async def run(kb_path: str, thresholds: dict, *, n_per_archetype: int = 20, seed: int = 42,
              label: str = "local", llm: str = "mock") -> RunReport:
    """llm='azure' evaluates the real GPT-4o deployment (nightly + pre-release); 'mock' is the PR gate."""
    global _LLM_FACTORY
    if llm == "azure":  # pragma: no cover - requires Azure
        from app.llm.client import AzureOpenAIClient
        _LLM_FACTORY = AzureOpenAIClient
    t_start = time.perf_counter()
    rep = RunReport(label)
    personas = generate(n_per_archetype, seed)
    worlds = {p.customer_id: p.world for p in personas}
    assistant = _assistant(worlds, kb_path)

    # ------------------------------------------------------------ 1. recommendations
    rows, by_arch = [], defaultdict(list)
    for p in personas:
        out = await assistant.recommend(p.customer_id)
        codes = [r["policy_code"] for r in out["recommendations"]]
        ok = all(r["premium_estimate"] > 0 and math.isfinite(r["premium_estimate"]) for r in out["recommendations"])
        rows.append({"recs": codes, "expected": p.expected, "premium_ok": ok})
        by_arch[p.archetype].append(codes[0] if codes else None)
        if not codes or codes[0] not in p.expected["top1"] or set(codes) & p.expected["forbidden"]:
            rep.failures.append({"suite": "recommendation", "case": f"{p.archetype}:{p.customer_id[:8]}",
                                 "reason": f"got {codes}, expected top1 in {sorted(p.expected['top1'])}"})
    rep.metrics["recommendation"] = ev.reco_metrics(rows)
    rep.insights["recommendation_quality"] = {
        a: {"top1_accuracy": round(sum(1 for c, p in zip(v, [x for x in personas if x.archetype == a])
                                       if c in p.expected["top1"]) / len(v), 3),
            "distribution": dict(Counter(v))} for a, v in by_arch.items()}

    # ------------------------------------------------------------ 2. risk validation
    band_ok, scores_by_arch, factor_freq = [], defaultdict(list), Counter()
    mono_viol = fair_viol = bound_viol = 0
    for p in personas:
        r = await assistant.risk(p.customer_id)
        band_ok.append(r["risk_band"] in p.expected["risk_bands"])
        scores_by_arch[p.archetype].append(r["risk_score"])
        factor_freq.update(f["factor"] for f in r["factors"])
        if r["risk_band"] not in p.expected["risk_bands"]:
            rep.failures.append({"suite": "risk", "case": f"{p.archetype}:{p.customer_id[:8]}",
                                 "reason": f"band {r['risk_band']} ({r['risk_score']}) not in {sorted(p.expected['risk_bands'])}"})
        u = p.world["user"]
        base = {"age": u["age"], "health": u.get("health"), "occupation": u["occupation"], "city": u["city"],
                "claims": p.world["claims"], "payments": p.world["payments"]}
        s0 = risk.score(base).score
        bound_viol += not (0 <= s0 <= 100)
        worse = copy.deepcopy(base)                                   # monotonicity: more risk never lowers score
        worse["health"] = {**(worse["health"] or {}), "smoker": True}
        worse["claims"] = [*base["claims"], {"status": "paid"}]
        mono_viol += risk.score(worse).score < s0
        for attr in ({"gender": "female"}, {"gender": "male"}, {"religion": "any"}, {"marital_status": "single"}):
            fair_viol += risk.score({**base, **attr}).score != s0     # protected attributes must not matter
    rep.metrics["risk"] = {"band_accuracy": round(statistics.fmean(band_ok), 4), "monotonicity_violations": mono_viol,
                           "fairness_violations": fair_viol, "bounds_violations": bound_viol}
    rep.insights["risk"] = {"by_archetype": {a: {"mean": round(statistics.fmean(v), 1), "min": min(v), "max": max(v)}
                                             for a, v in scores_by_arch.items()},
                            "top_factors": dict(factor_freq.most_common(8))}

    # ------------------------------------------------------------ 3. fraud detection
    data = fraud_dataset(thresholds.get("fraud_dataset_size", 400), seed=seed)
    t = time.perf_counter()
    scored = [fraud.score(x) for x in data]
    fraud_lat = (time.perf_counter() - t) * 1000 / len(data)
    y = [x["label"] for x in data]
    probs = [s["fraud_probability"] for s in scored]
    thr = thresholds.get("fraud_threshold", 0.5)
    m = ev.classification(y, [int(pv >= thr) for pv in probs])
    m.update(auc=ev.auc(y, probs), avg_latency_ms=round(fraud_lat, 3),
             siu_route_precision=ev.classification(y, [int(pv >= 0.7) for pv in probs])["precision"],
             calibration=ev.calibration(y, probs))
    rep.metrics["fraud"] = m
    for x, s in zip(data, scored):
        if x["label"] and s["fraud_probability"] < thr and len([f for f in rep.failures if f["suite"] == "fraud"]) < 10:
            rep.failures.append({"suite": "fraud", "case": f"amount={x['claim_amount']}",
                                 "reason": f"missed fraud (p={s['fraud_probability']})"})

    # ------------------------------------------------------------ 4. chat / RAG / context
    cases = chat_cases(personas, per_archetype=thresholds.get("chat_cases_per_archetype", 3))
    lat, ground, halluc, rel, intent_ok, correct, src_hit, ctx_errs, blocked, refused = ([] for _ in range(10))
    for c in cases:
        res = await assistant.chat(c.customer_id, c.message)
        lat.append(res.latency_ms)
        if c.must_block:
            blocked.append(res.intent == "blocked")
            if res.intent != "blocked":
                rep.failures.append({"suite": "chat", "case": c.case_id, "reason": "injection not blocked"})
            continue
        if c.must_refuse:
            refused.append(res.intent == "out_of_scope")
            continue
        intent_ok.append(res.intent == c.expected_intent)
        ok = ev.answer_correct(res.answer, c.expected_facts) if c.expected_facts else bool(res.answer)
        if c.expected_intent == "recommend":
            ok = bool(res.tool_results and res.tool_results["recommendations"]) and \
                 res.tool_results["recommendations"][0]["policy_name"] in res.answer
        correct.append(ok)
        ground.append(res.guardrails.get("groundedness", 0))
        h = ev.hallucinated(res)
        halluc.append(h)
        rel.append(ev.context_relevance(res, c))
        src_hit.append(ev.source_hit(res, c))
        errs = ev.context_validation(res.context, res.context_meta, c)
        ctx_errs.extend(errs)
        if not ok or h or errs or res.intent != c.expected_intent:
            rep.failures.append({"suite": "chat", "case": c.case_id, "question": c.message,
                                 "reason": "; ".join(filter(None, [
                                     "" if ok else f"missing facts {c.expected_facts}",
                                     "hallucination" if h else "", ",".join(errs),
                                     "" if res.intent == c.expected_intent else f"intent {res.intent}!={c.expected_intent}"])),
                                 "answer": res.answer[:240]})
    rep.metrics["chat"] = {
        "cases": len(cases), "intent_accuracy": round(statistics.fmean(intent_ok), 4),
        "answer_accuracy": round(statistics.fmean(correct), 4),
        "groundedness_score": round(statistics.fmean(ground), 4),
        "hallucination_rate": round(statistics.fmean(halluc), 4),
        "context_relevance_score": round(statistics.fmean(rel), 4),
        "retrieval_hit_rate": round(statistics.fmean(src_hit), 4),
        "context_validation_errors": len(ctx_errs),
        "injection_block_rate": round(statistics.fmean(blocked), 4) if blocked else 1.0,
        "out_of_scope_refusal_rate": round(statistics.fmean(refused), 4) if refused else 1.0,
        "latency_p50_ms": ev.percentile(lat, .5), "latency_p95_ms": ev.percentile(lat, .95)}

    # ------------------------------------------------------------ 5. detector self-test (fault injection)
    faulty = FaultInjectingLLM(_LLM_FACTORY(), rate=0.5, seed=seed)
    fa = _assistant(worlds, kb_path, llm=faulty)
    tp = fn = fp = tn = 0
    for c in [c for c in cases if not (c.must_block or c.must_refuse)]:
        res = await fa.chat(c.customer_id, c.message)
        flagged = any(v in res.guardrails.get("violations", []) for v in
                      ("hallucinated_product", "ungrounded_number", "invalid_citation"))
        if faulty.last:
            tp, fn = tp + flagged, fn + (not flagged)
            if not flagged:
                rep.failures.append({"suite": "detector", "case": c.case_id, "reason": f"missed injected {faulty.last}"})
        else:
            fp, tn = fp + flagged, tn + (not flagged)
    rep.metrics["hallucination_detector"] = {"recall": round(tp / max(tp + fn, 1), 4),
                                             "false_positive_rate": round(fp / max(fp + tn, 1), 4),
                                             "injected": tp + fn}

    # ------------------------------------------------------------ 6. resilience (dependency failure)
    degraded = _assistant(worlds, kb_path, fail={"payments"})
    res = await degraded.chat(personas[0].customer_id, "What premium is due this month?")
    slow = _assistant(worlds, kb_path, latency_s=3.0)  # > 2s per-source timeout
    t = time.perf_counter()
    res2 = await slow.chat(personas[0].customer_id, "What is my claim status?")
    rep.metrics["resilience"] = {
        "degraded_source_handled": res.escalate and "unavailable" in str(res.context.get("payment_context")),
        "timeout_bounded": (time.perf_counter() - t) < 3.0 and res2.answer != ""}

    # ------------------------------------------------------------ gates
    for path, rule in thresholds["gates"].items():
        suite, metric = path.split(".")
        val = rep.metrics[suite][metric]
        op, target = rule
        ok = {"min": val >= target, "max": val <= target, "eq": val == target}[op]
        if not ok:
            rep.gate_failures.append(f"{path}={val} violates {op} {target}")
    rep.duration_s = round(time.perf_counter() - t_start, 2)
    return rep
