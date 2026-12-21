from datetime import date

from fastapi.testclient import TestClient

import chainguard.api.app as api_module
from chainguard.api.app import app
from chainguard.erp.store import ERPService


def test_health():
    r = TestClient(app).get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_dashboard_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(api_module, "DEMO_RUN", tmp_path / "none.json")
    assert TestClient(app).get("/api/dashboard").status_code == 404


def test_approvals_missing_erp(monkeypatch, tmp_path):
    monkeypatch.setattr(api_module, "DEMO_ERP", tmp_path / "none.sqlite")
    assert TestClient(app).get("/api/approvals").status_code == 404


def test_approvals_decision_flow(monkeypatch, tmp_path, dataset):
    db = tmp_path / "erp.sqlite"
    erp = ERPService(db)
    erp.seed(dataset, date(2026, 12, 21))
    approval = erp.create_approval(
        task_id="T-API",
        policy_decision={"decision": "ESCALATE", "rule_id": "ROLE_SPEND_LIMIT"},
        payload={"action_type": "create_po", "amount": 90_000},
        justification="needs a human",
    )
    monkeypatch.setattr(api_module, "DEMO_ERP", db)
    client = TestClient(app)
    rows = client.get("/api/approvals").json()
    assert len(rows) == 1 and rows[0]["status"] == "pending"
    r = client.post(f"/api/approvals/{approval['approval_id']}/decide",
                    json={"approve": True, "decided_by": "tester"})
    assert r.status_code == 200
    rows = client.get("/api/approvals").json()
    assert rows[0]["status"] == "approved"
    assert rows[0]["decided_by"] == "tester"


def test_approval_unknown(monkeypatch, tmp_path, dataset):
    db = tmp_path / "erp.sqlite"
    ERPService(db).seed(dataset, date(2026, 12, 21))
    monkeypatch.setattr(api_module, "DEMO_ERP", db)
    r = TestClient(app).post("/api/approvals/APR-9999/decide",
                             json={"approve": True, "decided_by": "tester"})
    assert r.status_code == 404


def test_erp_orders_endpoint(monkeypatch, tmp_path, dataset):
    db = tmp_path / "erp.sqlite"
    ERPService(db).seed(dataset, date(2026, 12, 21))
    monkeypatch.setattr(api_module, "DEMO_ERP", db)
    r = TestClient(app).get("/api/erp/orders")
    assert r.status_code == 200
    assert len(r.json()) == 200


def test_erp_create_order_endpoint(monkeypatch, tmp_path, dataset):
    db = tmp_path / "erp.sqlite"
    ERPService(db).seed(dataset, date(2026, 12, 21))
    monkeypatch.setattr(api_module, "DEMO_ERP", db)
    client = TestClient(app)
    before = len(client.get("/api/erp/orders").json())
    r = client.post("/api/erp/orders", json={
        "supplier_id": "SUP-001", "part_id": "PART-001", "plant_id": "PLT-AUS",
        "port_id": "CNSHA", "qty": 5, "unit_price": 10.0,
        "due_date": "2026-12-30", "justification": "api test order",
    })
    assert r.status_code == 200, r.text
    assert len(client.get("/api/erp/orders").json()) == before + 1
    audit = client.get("/api/erp/audit").json()
    assert audit["verified"] is True
    assert any(e["action"] == "create_purchase_order" for e in audit["entries"])
