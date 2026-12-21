from datetime import date

from chainguard.eval.runner import evaluate_seed


def test_evaluate_seed_smoke():
    report = evaluate_seed(7, reference_date=date(2026, 12, 21), scenario_limit=2)
    summary = report["summary"]
    assert summary["scenarios"] == 2
    assert summary["policy_violations"] == 0
    assert summary["audit_ok"] is True
    assert summary["agent_cost"] > 0
    assert summary["false_alarm_accuracy"] == 1.0
    assert len(report["rows"]) == 2
    row = report["rows"][0]
    assert {"agent", "baselines", "truth", "signal"} <= set(row)
