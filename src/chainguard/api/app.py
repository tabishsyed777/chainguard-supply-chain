"""FastAPI app: dashboard API, mock ERP/TMS endpoints and the React frontend."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import config
from ..demo import DEMO_ERP, DEMO_RUN
from ..erp.store import ERPService
from ..util import read_json

app = FastAPI(title="ChainGuard", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _erp() -> ERPService:
    if not Path(DEMO_ERP).exists():
        raise HTTPException(404, "No demo ERP state. Run `make demo` first.")
    return ERPService(DEMO_ERP)


# ---------------------------------------------------------------------------
# dashboard
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "demo_ready": Path(DEMO_RUN).exists()}


@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    payload = read_json(DEMO_RUN)
    if not payload:
        raise HTTPException(404, "No dashboard payload. Run `make demo` first.")
    return payload


@app.get("/api/approvals")
def approvals(status: str | None = None) -> list[dict[str, Any]]:
    return _erp().approvals(status)


class ApprovalDecision(BaseModel):
    approve: bool
    decided_by: str = Field(min_length=2, max_length=80)


@app.post("/api/approvals/{approval_id}/decide")
def decide_approval(approval_id: str, body: ApprovalDecision) -> dict[str, Any]:
    erp = _erp()
    try:
        return erp.decide_approval(approval_id, body.approve, body.decided_by)
    except KeyError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.get("/api/benchmarks")
def benchmarks() -> dict[str, Any]:
    report = read_json(config.EVAL_DIR / "report.json")
    if not report:
        raise HTTPException(404, "No benchmark report. Run `make eval` first.")
    return report


@app.get("/api/provenance")
def provenance(seed: int = config.DEFAULT_SEED) -> dict[str, Any]:
    payload = read_json(config.seed_dir(seed) / "provenance.json")
    if not payload:
        raise HTTPException(404, "No provenance manifest. Run `make data` first.")
    return payload


# ---------------------------------------------------------------------------
# mock ERP / TMS
# ---------------------------------------------------------------------------
@app.get("/api/erp/orders")
def list_orders(status: str | None = None) -> list[dict[str, Any]]:
    return _erp().orders(status)


@app.get("/api/erp/inventory")
def list_inventory() -> list[dict[str, Any]]:
    return _erp().inventory()


@app.get("/api/erp/shipments")
def list_shipments() -> list[dict[str, Any]]:
    return _erp().shipments()


@app.get("/api/erp/audit")
def audit(task_id: str | None = None) -> dict[str, Any]:
    erp = _erp()
    entries = erp.audit_entries(task_id)
    ok, reason = erp.verify_audit()
    return {"entries": entries, "verified": ok, "reason": reason}


class CreatePO(BaseModel):
    supplier_id: str
    part_id: str
    plant_id: str
    port_id: str
    qty: int = Field(gt=0)
    unit_price: float = Field(gt=0)
    due_date: str
    justification: str = Field(min_length=8)
    priority: str = "high"


@app.post("/api/erp/orders")
def create_order(body: CreatePO) -> dict[str, Any]:
    erp = _erp()
    fields = body.model_dump()
    justification = fields.pop("justification")
    return erp.create_purchase_order(
        task_id="API", actor="api_user", justification=justification,
        policy_decision={"decision": "ALLOW", "rule_id": "API_CALL"}, **fields)


class Expedite(BaseModel):
    new_eta: str
    justification: str = Field(min_length=8)
    fee: float = 0.0


@app.patch("/api/erp/orders/{po_id}/expedite")
def expedite(po_id: str, body: Expedite) -> dict[str, Any]:
    erp = _erp()
    try:
        return erp.expedite_order(task_id="API", actor="api_user", po_id=po_id,
                                 new_eta=body.new_eta, justification=body.justification,
                                 policy_decision={"decision": "ALLOW", "rule_id": "API_CALL"},
                                 fee=body.fee)
    except KeyError as exc:
        raise HTTPException(404, str(exc))


class Reroute(BaseModel):
    new_port: str
    justification: str = Field(min_length=8)
    fee: float = 0.0


@app.post("/api/erp/shipments/{po_id}/reroute")
def reroute(po_id: str, body: Reroute) -> dict[str, Any]:
    erp = _erp()
    try:
        return erp.reroute_shipment(task_id="API", actor="api_user", po_id=po_id,
                                   new_port=body.new_port, justification=body.justification,
                                   policy_decision={"decision": "ALLOW", "rule_id": "API_CALL"},
                                   fee=body.fee)
    except KeyError as exc:
        raise HTTPException(404, str(exc))


class Transfer(BaseModel):
    from_plant: str
    to_plant: str
    part_id: str
    qty: int = Field(gt=0)
    justification: str = Field(min_length=8)


@app.post("/api/erp/inventory/transfer")
def transfer(body: Transfer) -> dict[str, Any]:
    erp = _erp()
    try:
        return erp.transfer_inventory(task_id="API", actor="api_user",
                                     policy_decision={"decision": "ALLOW", "rule_id": "API_CALL"},
                                     **body.model_dump())
    except (KeyError, ValueError) as exc:
        raise HTTPException(400, str(exc))


# ---------------------------------------------------------------------------
# frontend
# ---------------------------------------------------------------------------
_DIST = config.FRONTEND_DIR / "dist"
if _DIST.exists():
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str) -> FileResponse:
        candidate = _DIST / path
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_DIST / "index.html")
