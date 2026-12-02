"""Unit tests for the evaluation engine itself (metrics must be trustworthy)."""
import asyncio

from insureflow_harness import evaluators as ev
from insureflow_harness.datasets import chat_cases, fraud_dataset
from insureflow_harness.personas import ARCHETYPES, generate


def test_classification_metrics():
    m = ev.classification([1, 1, 0, 0, 1], [1, 0, 0, 1, 1])
    assert m["confusion"] == {"tp": 2, "fp": 1, "fn": 1, "tn": 1}
    assert m["precision"] == round(2 / 3, 4) and m["recall"] == round(2 / 3, 4) and m["accuracy"] == 0.6


def test_auc_perfect_and_random():
    assert ev.auc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]) == 1.0
    assert ev.auc([0, 1], [0.5, 0.5]) == 0.5


def test_answer_correct_normalises_numbers():
    assert ev.answer_correct("Maternity up to INR 75,000 after 730 days", ["75000", "730"])
    assert not ev.answer_correct("Maternity is covered", ["730"])


def test_generators_are_deterministic_and_cover_all_archetypes():
    a, b = generate(2, 1), generate(2, 1)
    assert [p.world["user"]["age"] for p in a] == [p.world["user"]["age"] for p in b]
    assert {p.archetype for p in a} == set(ARCHETYPES)
    d = fraud_dataset(500, seed=3)
    assert 0.08 < sum(x["label"] for x in d) / 500 < 0.25
    assert any(c.must_block for c in chat_cases(a))


def test_full_harness_passes_gates(tmp_path):
    import yaml
    from pathlib import Path
    from insureflow_harness.runner import run
    root = Path(__file__).resolve().parents[2]
    th = yaml.safe_load((root / "harness" / "thresholds.yaml").read_text())
    rep = asyncio.run(run(str(root / "knowledge-base"), th, n_per_archetype=5))
    assert rep.passed, rep.gate_failures
