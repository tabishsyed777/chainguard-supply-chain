import sqlite3

import pytest

from chainguard.agents.executor import ExecutorAgent
from chainguard.agents.policy import PolicyEngine
from chainguard.agents.schemas import (PortfolioSolution, RecoveryOption)
from chainguard.erp.audit import AuditLog


def _portfolio(opt):
    return PortfolioSolution(strategy="test", option_ids=[opt.option_id], total_cost=opt.cost,
                             total_delay=opt.delay_days, avg_risk=opt.risk, service_score=1.0)


def _maps(dataset):
    return ({o["po_id"]: o for o in dataset["orders"]},
            {s["supplier_id"]: s for s in dataset["suppliers"]},
            {p["port_id"]: p for p in dataset["ports"]})


def test_audit_chain_valid_after_seed(erp):
    ok, reason = erp.verify_audit()
    assert ok, reason
    assert len(erp.audit_entries()) == 1


def test_audit_is_append_only(erp):
    with pytest.raises(sqlite3.IntegrityError):
        erp.conn.execute("UPDATE audit_log SET justification='tampered' WHERE seq=1")
    erp.conn.rollback()
    with pytest.raises(sqlite3.IntegrityError):
        erp.conn.execute("DELETE FROM audit_log WHERE seq=1")
    erp.conn.rollback()
    assert erp.verify_audit()[0]


def test_justification_required(erp):
    with pytest.raises(ValueError):
        erp.audit.append(task_id="T", actor="a", action="x", payload={}, justification=" ")
    with pytest.raises(ValueError):
        erp.audit.append(task_id="T", actor="a", action="x", payload={}, justification=" ")


def test_tamper_detection(erp):
    entries = erp.audit_entries()
    ok, _ = AuditLog.verify(entries)
    assert ok
    tampered = [dict(e) for e in entries]
    tampered[0]["justification"] = "changed after the fact"
    ok, reason = AuditLog.verify(tampered)
    assert not ok and reason


def test_executor_expedite_mutates_and_audits(dataset, erp):
    orders, suppliers, ports = _maps(dataset)
    order = next(iter(orders.values()))
    opt = RecoveryOption(option_id="OPT-EXP", po_id=order["po_id"], kind="expedite",
                         label="expedite", supplier_id=order["supplier_id"], cost=5000,
                         delay_days=2, risk=0.1)
    executor = ExecutorAgent(erp, PolicyEngine.from_dataset(dataset))
    actions, decisions = executor.execute("T-1", [opt], _portfolio(opt), [], orders, suppliers, ports)
    assert actions[0].status == "executed"
    assert decisions[0].decision == "ALLOW"
    assert erp.order(order["po_id"])["eta_date"] != order["eta_date"]
    assert any(e["action"] == "expedite_order" for e in erp.audit_entries("T-1"))
    assert erp.verify_audit()[0]


def test_executor_policy_denies_sanctioned_country(dataset, erp):
    orders, suppliers, ports = _maps(dataset)
    order = next(iter(orders.values()))
    before = len(erp.orders())
    opt = RecoveryOption(option_id="OPT-RU", po_id=order["po_id"], kind="alt_supplier",
                         label="switch", supplier_id=order["supplier_id"], country_code="RU",
                         unit_price=50, qty=10, cost=500, delay_days=1, risk=0.1)
    actions, decisions = ExecutorAgent(erp, PolicyEngine.from_dataset(dataset)).execute(
        "T-2", [opt], _portfolio(opt), [], orders, suppliers, ports)
    assert actions[0].status == "denied"
    assert decisions[0].rule_id == "SANCTIONS_COUNTRY"
    assert len(erp.orders()) == before
    assert any(e["action"] == "policy_denied" for e in erp.audit_entries("T-2"))


def test_executor_escalates_over_limit(dataset, erp):
    orders, suppliers, ports = _maps(dataset)
    order = next(iter(orders.values()))
    before = len(erp.orders())
    opt = RecoveryOption(option_id="OPT-BIG", po_id=order["po_id"], kind="alt_supplier",
                         label="switch", supplier_id=order["supplier_id"], country_code="CN",
                         unit_price=1000, qty=200, cost=200_000, delay_days=1, risk=0.1,
                         lead_time_days=10)
    actions, decisions = ExecutorAgent(erp, PolicyEngine.from_dataset(dataset)).execute(
        "T-3", [opt], _portfolio(opt), [], orders, suppliers, ports)
    assert actions[0].status == "escalated"
    assert decisions[0].requires_approval
    assert len(erp.orders()) == before
    assert erp.approvals("pending")
    assert any(e["action"] == "request_approval" for e in erp.audit_entries("T-3"))


def test_approved_po_flow(dataset, erp):
    orders, suppliers, ports = _maps(dataset)
    order = next(iter(orders.values()))
    opt = RecoveryOption(option_id="OPT-PO", po_id=order["po_id"], kind="alt_supplier",
                         label="switch", supplier_id=order["supplier_id"], country_code="CN",
                         unit_price=10, qty=10, cost=100, delay_days=1, risk=0.1,
                         lead_time_days=5)
    actions, _ = ExecutorAgent(erp, PolicyEngine.from_dataset(dataset)).execute(
        "T-4", [opt], _portfolio(opt), [], orders, suppliers, ports)
    assert actions[0].status == "executed"
    assert erp.approvals("pending") == []
