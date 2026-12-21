from chainguard.agents.orchestrator import ChainGuardPipeline
from chainguard.agents.policy import PolicyEngine
from chainguard.faults import FaultInjector


def _run(dataset, graph, erp, scenario, faults=None):
    pipe = ChainGuardPipeline(dataset, graph, erp, seed=7, faults=faults,
                              policy=PolicyEngine.from_dataset(dataset))
    return pipe.run(f"T-{scenario.scenario_id}", scenario.events,
                    {"source": "scenario-fixture"}, scenario.scenario_id)


def test_tool_timeout_falls_back_and_is_audited(dataset, graph, erp, by_id):
    result = _run(dataset, graph, erp, by_id["SCN-10"], FaultInjector(tool_timeout=True))
    assert any("tool timeout" in e.lower() for e in result.errors)
    assert result.faults["fired"]
    actions = [e["action"] for e in erp.audit_entries(f"T-{by_id['SCN-10'].scenario_id}")]
    assert "tool_timeout_fallback" in actions


def test_false_alarm_writes_stand_down_audit(dataset, graph, erp, by_id):
    result = _run(dataset, graph, erp, by_id["SCN-15"])
    assert result.stand_down
    actions = [e["action"] for e in erp.audit_entries(f"T-{by_id['SCN-15'].scenario_id}")]
    assert "stand_down" in actions


def test_real_event_produces_policy_clean_actions(dataset, graph, erp, by_id):
    result = _run(dataset, graph, erp, by_id["SCN-01"])
    assert not result.stand_down
    assert result.actions
    assert all(a.status in ("executed", "escalated") for a in result.actions)
    assert all(d.decision == "ALLOW" for d in result.policy)
    assert erp.verify_audit()[0]
