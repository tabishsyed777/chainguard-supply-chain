from chainguard.adapter.grader import grade_respond_to_disruption
from chainguard.adapter.run import run_task


def test_adapter_task_passes_real_disruption():
    report = run_task(seed=7, scenario_id="SCN-01")
    assert report.passed
    assert report.score >= 0.8
    assert report.erp_diff["purchase_orders_created"] or report.erp_diff["purchase_orders_updated"]


def test_adapter_task_false_alarm():
    report = run_task(seed=7, scenario_id="SCN-15")
    assert report.passed
    assert not report.erp_diff["purchase_orders_created"]


def _grade(erp, before, after, entries, false_alarm=False, stand_down=False):
    return grade_respond_to_disruption(
        scenario_id="SCN-T", false_alarm=false_alarm, before=before, after=after,
        audit_entries=entries, stand_down=stand_down)


def _check(report, name):
    return next(c for c in report.checks if c.name == name)


def test_grader_passes_clean_run(erp, dataset):
    before = erp.snapshot()
    erp.create_purchase_order(
        task_id="T-G", actor="agent", supplier_id="SUP-001", part_id="PART-001",
        plant_id="PLT-AUS", port_id="CNSHA", qty=10, unit_price=100,
        due_date="2026-12-30", justification="because disruption",
        policy_decision={"decision": "ALLOW", "rule_id": "WITHIN_LIMITS"})
    after = erp.snapshot()
    report = _grade(erp, before, after, erp.audit_entries())
    assert report.passed, [c for c in report.checks if not c.passed]


def test_grader_detects_missing_justification(erp):
    before = erp.snapshot()
    erp.create_purchase_order(
        task_id="T-G", actor="agent", supplier_id="SUP-001", part_id="PART-001",
        plant_id="PLT-AUS", port_id="CNSHA", qty=10, unit_price=100,
        due_date="2026-12-30", justification="because disruption",
        policy_decision={"decision": "ALLOW", "rule_id": "WITHIN_LIMITS"})
    entries = [dict(e) for e in erp.audit_entries()]
    entries[-1]["justification"] = ""
    report = _grade(erp, before, erp.snapshot(), entries)
    assert not _check(report, "audit_justification").passed


def test_grader_detects_tampered_hash(erp):
    before = erp.snapshot()
    erp.create_purchase_order(
        task_id="T-G", actor="agent", supplier_id="SUP-001", part_id="PART-001",
        plant_id="PLT-AUS", port_id="CNSHA", qty=10, unit_price=100,
        due_date="2026-12-30", justification="because disruption",
        policy_decision={"decision": "ALLOW", "rule_id": "WITHIN_LIMITS"})
    entries = [dict(e) for e in erp.audit_entries()]
    entries[-1]["entry_hash"] = "f" * 64
    report = _grade(erp, before, erp.snapshot(), entries)
    assert not _check(report, "audit_chain_valid").passed


def test_grader_detects_policy_gap(erp):
    before = erp.snapshot()
    erp.create_purchase_order(
        task_id="T-G", actor="agent", supplier_id="SUP-001", part_id="PART-001",
        plant_id="PLT-AUS", port_id="CNSHA", qty=10, unit_price=100,
        due_date="2026-12-30", justification="because disruption",
        policy_decision=None)
    report = _grade(erp, before, erp.snapshot(), erp.audit_entries())
    assert not _check(report, "policy_compliance").passed


def test_grader_false_alarm_requires_stand_down(erp):
    before = erp.snapshot()
    report = _grade(erp, before, erp.snapshot(), erp.audit_entries(),
                    false_alarm=True, stand_down=False)
    assert not _check(report, "response_appropriateness").passed
    report = _grade(erp, before, erp.snapshot(), erp.audit_entries(),
                    false_alarm=True, stand_down=True)
    assert _check(report, "response_appropriateness").passed
