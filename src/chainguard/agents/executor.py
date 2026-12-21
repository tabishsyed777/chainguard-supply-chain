"""Executor agent: policy-checked writes to the mock ERP/TMS with audit trail.

Every attempted action produces an :class:`ExecutedAction`:
ALLOW -> ERP mutation (which appends its own audit entry),
ESCALATE -> approval request (audited, no order mutation),
DENY -> audited refusal, no mutation.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from ..erp.store import ERPService
from ..util import parse_date
from .policy import PolicyEngine, PolicyRequest
from .schemas import (ExecutedAction, NegotiationResult, PolicyDecision,
                      PortfolioSolution, RecoveryOption)


class ExecutorAgent:
    def __init__(self, erp: ERPService, policy: PolicyEngine, actor: str = "recovery_agent"):
        self.erp = erp
        self.policy = policy
        self.actor = actor

    def execute(
        self,
        task_id: str,
        options: list[RecoveryOption],
        portfolio: PortfolioSolution | None,
        negotiations: list[NegotiationResult],
        orders: dict[str, dict[str, Any]],
        suppliers: dict[str, dict[str, Any]],
        ports: dict[str, dict[str, Any]],
        reference_date: date | None = None,
    ) -> tuple[list[ExecutedAction], list[PolicyDecision]]:
        today = reference_date or date.today()
        selected = [o for o in options if portfolio is None or o.option_id in set(portfolio.option_ids)]
        selected = [o for o in selected if o.kind != "do_nothing"]
        actions: list[ExecutedAction] = []
        decisions: list[PolicyDecision] = []
        neg_by_po = {n.po_id: n for n in negotiations}
        for i, opt in enumerate(selected, 1):
            order = orders[opt.po_id]
            supplier_id = opt.supplier_id or order["supplier_id"]
            supplier = suppliers[supplier_id]
            country = opt.country_code or supplier["country_code"]
            amount, unit_price, qty = self._terms(opt, order, neg_by_po.get(opt.po_id))
            req = PolicyRequest(
                action_type=self._action_type(opt.kind), amount=amount,
                vendor_id=supplier_id, country=country, role=self.actor,
                justification=self._justification(opt, order, supplier),
                po_id=opt.po_id,
            )
            decision = self.policy.evaluate(req)
            decisions.append(decision)
            action = ExecutedAction(
                action_id=f"ACT-{i:03d}-{opt.po_id}", kind=opt.kind, po_id=opt.po_id,
                option_id=opt.option_id, amount=round(amount, 2),
                policy_rule=decision.rule_id, justification=req.justification,
            )
            try:
                if decision.decision == "DENY":
                    action.status = "denied"
                    entry = self.erp.audit.append(
                        task_id=task_id, actor=self.actor, action="policy_denied",
                        payload={"option_id": opt.option_id, "amount": amount},
                        justification=req.justification,
                        policy_decision=decision.model_dump(),
                    )
                    action.audit_id = entry["entry_id"]
                elif decision.decision == "ESCALATE":
                    approval = self.erp.create_approval(
                        task_id=task_id, policy_decision=decision.model_dump(),
                        payload={"action_type": req.action_type, "option_id": opt.option_id,
                                 "po_id": opt.po_id, "amount": amount,
                                 "vendor_id": supplier_id, "country": country},
                        justification=req.justification,
                    )
                    action.status = "escalated"
                    action.erp_ref = approval["approval_id"]
                    action.audit_id = approval["audit_id"]
                else:
                    result = self._apply(task_id, opt, order, supplier, ports, unit_price,
                                         qty, today, decision, req.justification)
                    action.status = "executed"
                    action.erp_ref = result.get("po_id") or result.get("audit_id")
                    action.audit_id = result.get("audit_id")
            except Exception as exc:  # pragma: no cover - defensive
                action.status = "failed"
                action.justification += f" (execution error: {exc})"
            actions.append(action)
        return actions, decisions

    # ------------------------------------------------------------------
    def _terms(self, opt: RecoveryOption, order: dict[str, Any],
               neg: NegotiationResult | None) -> tuple[float, float, int]:
        qty = int(opt.qty or order["qty"])
        if opt.kind == "alt_supplier":
            price = float(opt.unit_price or order["unit_price"])
            if neg and neg.agreed and neg.final_price:
                price = float(neg.final_price)
            return qty * price, price, qty
        return float(opt.cost), float(order["unit_price"]), qty

    @staticmethod
    def _action_type(kind: str) -> str:
        return {"expedite": "expedite", "reroute": "reroute",
                "alt_supplier": "create_po", "reallocate": "reallocate"}.get(kind, kind)

    @staticmethod
    def _justification(opt: RecoveryOption, order: dict[str, Any],
                       supplier: dict[str, Any]) -> str:
        return (f"Recovery {opt.kind} for {opt.po_id} ({order['priority']} priority, "
                f"plant {order['plant_id']}, part {order['part_id']}) with "
                f"{supplier['name']} [{supplier['supplier_id']}]. Option {opt.option_id}: "
                f"cost ${opt.cost:,.2f}, residual delay {opt.delay_days:.1f}d, "
                f"risk {opt.risk:.2f}.")

    def _apply(self, task_id: str, opt: RecoveryOption, order: dict[str, Any],
               supplier: dict[str, Any], ports: dict[str, dict[str, Any]],
               unit_price: float, qty: int, today: date, decision: PolicyDecision,
               justification: str) -> dict[str, Any]:
        policy_dict = decision.model_dump()
        if opt.kind == "expedite":
            eta = max(parse_date(order["eta_date"]), today) + timedelta(days=max(1, int(opt.delay_days)))
            return self.erp.expedite_order(
                task_id=task_id, actor=self.actor, po_id=opt.po_id,
                new_eta=eta.isoformat(), justification=justification,
                policy_decision=policy_dict, fee=opt.cost)
        if opt.kind == "reroute":
            new_port = opt.details.get("new_port") or order["port_id"]
            return self.erp.reroute_shipment(
                task_id=task_id, actor=self.actor, po_id=opt.po_id, new_port=new_port,
                justification=justification, policy_decision=policy_dict, fee=opt.cost)
        if opt.kind == "reallocate":
            return self.erp.transfer_inventory(
                task_id=task_id, actor=self.actor,
                from_plant=opt.details["from_plant"], to_plant=order["plant_id"],
                part_id=order["part_id"], qty=int(opt.details["qty"]),
                justification=justification, policy_decision=policy_dict, fee=opt.cost)
        if opt.kind == "alt_supplier":
            due = today + timedelta(days=max(2, int(opt.lead_time_days or 7)))
            created = self.erp.create_purchase_order(
                task_id=task_id, actor=self.actor, supplier_id=supplier["supplier_id"],
                part_id=order["part_id"], plant_id=order["plant_id"],
                port_id=supplier["port_id"], qty=qty, unit_price=unit_price,
                due_date=due.isoformat(), justification=justification,
                policy_decision=policy_dict, priority=order["priority"])
            self.erp.update_order_status(
                task_id=task_id, actor=self.actor, po_id=opt.po_id, status="recovery_pending",
                justification=f"Original PO superseded by replacement {created['po_id']}.",
                policy_decision=policy_dict)
            return created
        raise ValueError(f"unsupported option kind {opt.kind}")
