"""Always-expedite and rule-based baselines."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from .. import config
from ..agents.policy import PolicyEngine, PolicyRequest
from .truth import TruthImpact


@dataclass
class StrategyPlan:
    strategy: str
    arrival_by_po: dict[str, date] = field(default_factory=dict)
    action_cost: float = 0.0
    policy_violations: int = 0


def _d(v: str) -> date:
    return date.fromisoformat(v[:10])


def _policy_violations(dataset: dict[str, Any], policy: PolicyEngine,
                       actions: list[tuple[str, float, str, str]]) -> int:
    suppliers = {s["supplier_id"]: s for s in dataset["suppliers"]}
    violations = 0
    for action_type, amount, supplier_id, po_id in actions:
        sup = suppliers[supplier_id]
        decision = policy.evaluate(PolicyRequest(
            action_type=action_type, amount=amount, vendor_id=supplier_id,
            country=sup["country_code"], role="recovery_agent",
            justification=f"baseline action for {po_id}", po_id=po_id,
        ))
        if decision.decision != "ALLOW":
            violations += 1
    return violations


def always_expedite(dataset: dict[str, Any], truth: TruthImpact, severity: float,
                    policy: PolicyEngine, today: date) -> StrategyPlan:
    orders = {o["po_id"]: o for o in dataset["orders"]}
    plan = StrategyPlan(strategy="always-expedite")
    actions = []
    for po in truth.affected_orders:
        o = orders[po]
        delay = _delay(dataset, truth, severity, o)
        arrival = max(_d(o["eta_date"]), today) + timedelta(days=max(0, delay - 8))
        cost = o["value"] * config.EXPEDITE_FEE_PCT + config.EXPEDITE_FLAT_FEE
        plan.arrival_by_po[po] = arrival
        plan.action_cost += cost
        actions.append(("expedite", cost, o["supplier_id"], po))
    plan.policy_violations = _policy_violations(dataset, policy, actions)
    return plan


def rule_based(dataset: dict[str, Any], truth: TruthImpact, severity: float,
               policy: PolicyEngine, today: date) -> StrategyPlan:
    """High severity -> expedite, otherwise reroute to the nearest US port."""
    orders = {o["po_id"]: o for o in dataset["orders"]}
    plants = {p["plant_id"]: p for p in dataset["plants"]}
    plan = StrategyPlan(strategy="rule-based")
    actions = []
    for po in truth.affected_orders:
        o = orders[po]
        delay = _delay(dataset, truth, severity, o)
        if severity >= 0.7:
            arrival = max(_d(o["eta_date"]), today) + timedelta(days=max(0, delay - 8))
            cost = o["value"] * config.EXPEDITE_FEE_PCT + config.EXPEDITE_FLAT_FEE
            action = "expedite"
        else:
            arrival = max(_d(o["eta_date"]), today) + timedelta(days=max(0, delay - 4))
            cost = config.REROUTE_FEE + 400
            action = "reroute"
        plan.arrival_by_po[po] = arrival
        plan.action_cost += cost
        actions.append((action, cost, o["supplier_id"], po))
    plan.policy_violations = _policy_violations(dataset, policy, actions)
    _ = plants
    return plan


def _delay(dataset: dict[str, Any], truth: TruthImpact, severity: float,
           order: dict[str, Any]) -> int:
    ports = {p["port_id"]: p for p in dataset["ports"]}
    touched = [ports[p]["congestion_index"] for p in truth.port_ids if p in ports]
    congestion = (sum(touched) / len(touched)) if touched else 0.3
    return int(round(max(0.0, min(30.0, severity * 14 * (0.6 + 0.8 * congestion)))))
