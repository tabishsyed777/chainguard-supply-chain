"""Build the interactive demo: a real (or scenario) event through to an approved PO."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from . import config
from .agents.orchestrator import ChainGuardPipeline
from .agents.policy import PolicyEngine, PolicyRequest
from .agents.schemas import PolicyDecision
from .agents.signal import SignalAgent
from .data.events import EventFeed
from .erp.store import ERPService
from .eval.runner import ensure_dataset
from .eval.scenarios import build_scenarios
from .faults import FaultInjector
from .graph.store import build_graph_for_seed
from .util import parse_date, read_json, write_json

DEMO_ERP = config.DEMO_DIR / "erp.sqlite"
DEMO_RUN = config.DEMO_DIR / "run.json"


def _choose_events(dataset: dict[str, Any], live: bool,
                   scenario_id: str | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if live:
        feed = EventFeed().fetch_live(limit=40)
        agent = SignalAgent(dataset)
        order_ports = {p for o in dataset["orders"] if o["status"] == "open"
                       for p in (o["port_id"], o.get("gateway_port_id")) if p}
        supplier_by_id = {s["supplier_id"]: s for s in dataset["suppliers"]}
        order_countries = {supplier_by_id[o["supplier_id"]]["country_code"]
                           for o in dataset["orders"] if o["status"] == "open"}
        candidates = []
        for ev in feed["events"]:
            sig = agent.analyze([ev])
            if sig.stand_down or not (sig.ports or sig.countries):
                continue
            intersects = bool(set(sig.ports) & order_ports) or bool(set(sig.countries) & order_countries)
            if not intersects:
                continue
            candidates.append((len(sig.ports) * 2 + sig.severity, ev, sig))
        if candidates:
            _, ev, sig = max(candidates, key=lambda x: x[0])
            return [ev], {
                "mode": "live", "source": feed["source"], "query": feed["query"],
                "errors": feed["errors"], "fetched_at": feed["fetched_at"],
                "event": ev, "signal_preview": sig.model_dump(),
                "provenance": "real news event (headline/summary fetched live)",
            }
    scenarios = build_scenarios(dataset)
    sc = next((s for s in scenarios if s.scenario_id == (scenario_id or "SCN-01")), scenarios[0])
    return sc.events, {
        "mode": "scenario", "scenario_id": sc.scenario_id, "name": sc.name,
        "fallback_reason": ("no live event intersecting the supply-chain network"
                            if live else "scenario requested"),
        "false_alarm": sc.false_alarm, "faults": sc.faults,
        "source": "scenario-fixture",
        "provenance": "synthetic scenario fixture",
    }


def _strategic_po(result, pipeline: ChainGuardPipeline, erp: ERPService,
                  dataset: dict[str, Any], task_id: str, today: date) -> dict[str, Any]:
    orders = {o["po_id"]: o for o in dataset["orders"]}
    suppliers = {s["supplier_id"]: s for s in dataset["suppliers"]}
    executed_alts = [a for a in result.actions
                     if a.kind == "alt_supplier" and a.status == "executed"]
    if executed_alts:
        return {"created": True, "po_id": executed_alts[0].erp_ref,
                "path": "pipeline policy-approved"}
    alt_options = sorted([o for o in result.options if o.kind == "alt_supplier"],
                         key=lambda o: (o.qty or 0) * (o.unit_price or 0))
    if not alt_options:
        return {"created": False, "reason": "no alternate-supplier option available"}
    negotiations = {n.po_id: n for n in result.negotiations if n.agreed}
    opt = next((o for o in alt_options if o.po_id in negotiations), alt_options[0])
    neg = negotiations.get(opt.po_id)
    order = orders[opt.po_id]
    supplier = suppliers[opt.supplier_id or order["supplier_id"]]
    unit_price = float(neg.final_price) if (neg and neg.final_price) else float(opt.unit_price or order["unit_price"])
    qty = int(opt.qty or order["qty"])
    amount = round(qty * unit_price, 2)
    justification = (f"Demo: secure {qty} units of {order['part_id']} from {supplier['name']} "
                     f"after disruption affecting {opt.po_id}.")
    decision = pipeline.policy.evaluate(PolicyRequest(
        action_type="create_po", amount=amount, vendor_id=supplier["supplier_id"],
        country=supplier["country_code"], role="recovery_agent",
        justification=justification, po_id=opt.po_id))
    approval_path = None
    if decision.decision == "ESCALATE":
        approval = erp.create_approval(
            task_id=task_id, policy_decision=decision.model_dump(),
            payload={"action_type": "create_po", "option_id": opt.option_id,
                     "po_id": opt.po_id, "amount": amount,
                     "vendor_id": supplier["supplier_id"], "country": supplier["country_code"]},
            justification=justification)
        erp.decide_approval(approval["approval_id"], True, "demo_approver", task_id=task_id)
        approval_path = approval["approval_id"]
        effective = PolicyDecision(
            decision="ALLOW", rule_id="HUMAN_APPROVAL", amount=amount,
            reasons=[f"Human approval {approval_path} after escalation"],
            role="recovery_agent", vendor_id=supplier["supplier_id"],
            country=supplier["country_code"])
    elif decision.decision == "ALLOW":
        effective = decision
    else:
        return {"created": False, "reason": f"policy {decision.decision}: {decision.rule_id}"}
    po = erp.create_purchase_order(
        task_id=task_id, actor="recovery_agent", supplier_id=supplier["supplier_id"],
        part_id=order["part_id"], plant_id=order["plant_id"], port_id=supplier["port_id"],
        qty=qty, unit_price=unit_price,
        due_date=(today + timedelta(days=int(supplier["lead_time_days"]))).isoformat(),
        justification=justification, policy_decision=effective.model_dump(),
        priority=order["priority"])
    erp.update_order_status(
        task_id=task_id, actor="recovery_agent", po_id=opt.po_id,
        status="recovery_pending",
        justification=f"Original PO superseded by demo replacement {po['po_id']}.",
        policy_decision=effective.model_dump())
    return {"created": True, "po_id": po["po_id"], "supplier_id": supplier["supplier_id"],
            "amount": amount, "qty": qty, "unit_price": unit_price,
            "approval_id": approval_path,
            "path": "human-approved" if approval_path else "policy-approved"}


def _ensure_pending_approval(result, pipeline: ChainGuardPipeline, erp: ERPService,
                             dataset: dict[str, Any], task_id: str) -> str | None:
    pending = erp.approvals("pending")
    if pending:
        return pending[0]["approval_id"]
    suppliers = {s["supplier_id"]: s for s in dataset["suppliers"]}
    orders = {o["po_id"]: o for o in dataset["orders"]}
    alts = sorted([o for o in result.options if o.kind == "alt_supplier"],
                  key=lambda o: (o.qty or 0) * (o.unit_price or 0), reverse=True)
    for opt in alts:
        order = orders[opt.po_id]
        supplier = suppliers[opt.supplier_id or order["supplier_id"]]
        amount = (opt.qty or order["qty"]) * (opt.unit_price or order["unit_price"])
        justification = f"Strategic alternate {opt.option_id} pending human approval."
        decision = pipeline.policy.evaluate(PolicyRequest(
            action_type="create_po", amount=amount, vendor_id=supplier["supplier_id"],
            country=supplier["country_code"], role="recovery_agent",
            justification=justification, po_id=opt.po_id))
        if decision.decision == "ESCALATE":
            approval = erp.create_approval(
                task_id=task_id, policy_decision=decision.model_dump(),
                payload={"action_type": "create_po", "option_id": opt.option_id,
                         "po_id": opt.po_id, "amount": amount,
                         "vendor_id": supplier["supplier_id"],
                         "country": supplier["country_code"]},
                justification=justification)
            return approval["approval_id"]
    return None


def build_dashboard_payload(result, graph, dataset: dict[str, Any], erp: ERPService,
                            event_meta: dict[str, Any], approved_po: dict[str, Any],
                            pending_approval: str | None) -> dict[str, Any]:
    signal = result.signal
    ports = []
    zones = []
    disrupted_ports = set(signal.ports if signal else [])
    disrupted_countries = set(signal.countries if signal else [])
    for port in dataset["ports"]:
        hit = port["port_id"] in disrupted_ports or port["country_code"] in disrupted_countries
        ports.append({**port, "disrupted": hit, "provenance": config.REAL})
        if hit:
            zones.append({"port_id": port["port_id"], "lat": port["lat"], "lon": port["lon"],
                          "severity": signal.severity if signal else 0,
                          "radius_km": int(120 + 380 * (signal.severity if signal else 0))})
    subgraph = graph.impact_subgraph(signal.ports if signal else [],
                                     signal.countries if signal else [], max_orders=14)
    selected_ids = set(result.selected_portfolio.option_ids) if result.selected_portfolio else set()
    options = [o.model_dump() for o in result.options if o.option_id in selected_ids]
    alt_shortlist = [o.model_dump() for o in result.options if o.kind == "alt_supplier"][:10]
    benchmark = read_json(config.EVAL_DIR / "report.json", {})
    provenance = read_json(config.seed_dir(dataset["meta"]["seed"]) / "provenance.json", {})
    audit = erp.audit_entries()
    audit_ok, audit_reason = erp.verify_audit()
    return {
        "generated_at": event_meta.get("fetched_at") or date.today().isoformat(),
        "event": event_meta,
        "signal": signal.model_dump() if signal else None,
        "impact": result.impact.model_dump() if result.impact else None,
        "stand_down": result.stand_down,
        "map": {"ports": ports, "zones": zones,
                "plants": dataset["plants"]},
        "graph": graph.to_react_flow(subgraph),
        "options": options + alt_shortlist,
        "portfolios": [p.model_dump() for p in result.portfolios],
        "selected_portfolio": result.selected_portfolio.model_dump() if result.selected_portfolio else None,
        "negotiations": [n.model_dump() for n in result.negotiations],
        "policy": [p.model_dump() if hasattr(p, "model_dump") else p for p in result.policy],
        "actions": [a.model_dump() for a in result.actions],
        "approved_po": approved_po,
        "pending_approval": pending_approval,
        "approvals": erp.approvals(),
        "audit": audit[-80:],
        "audit_verified": audit_ok,
        "audit_reason": audit_reason,
        "benchmark": benchmark,
        "provenance": provenance,
        "faults": result.faults,
    }


def run_demo(seed: int = 7, live: bool = False, scenario_id: str | None = None,
             reference_date: date | None = None) -> dict[str, Any]:
    ref = reference_date or config.today()
    dataset = ensure_dataset(seed, ref)
    today = parse_date(dataset["meta"]["reference_date"])
    graph = build_graph_for_seed(seed, dataset)
    config.DEMO_DIR.mkdir(parents=True, exist_ok=True)
    if DEMO_ERP.exists():
        DEMO_ERP.unlink()
    erp = ERPService(DEMO_ERP)
    erp.seed(dataset, today)
    policy = PolicyEngine.from_dataset(dataset)
    events, event_meta = _choose_events(dataset, live, scenario_id)
    faults = FaultInjector(seed=seed, **(event_meta.get("faults") or {}))
    pipeline = ChainGuardPipeline(dataset, graph, erp, seed=seed, faults=faults, policy=policy)
    task_id = f"TASK-DEMO-{seed}"
    result = pipeline.run(task_id, events, {"source": event_meta.get("source", "demo")},
                          scenario_id=event_meta.get("scenario_id", "LIVE"))
    approved_po = _strategic_po(result, pipeline, erp, dataset, task_id, today)
    pending = _ensure_pending_approval(result, pipeline, erp, dataset, task_id)
    payload = build_dashboard_payload(result, graph, dataset, erp, event_meta,
                                      approved_po, pending)
    write_json(DEMO_RUN, payload)
    return payload
