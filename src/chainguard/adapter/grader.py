"""Grade a "respond to this disruption" task by ERP state diff + audit checks.

The grader never trusts the agent's own report. It compares the ERP snapshot
before/after and validates the append-only audit log that accompanies the
mutations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..erp.audit import AuditLog

MUTATION_ACTIONS = {
    "create_purchase_order", "expedite_order", "reroute_shipment",
    "transfer_inventory", "update_order_status",
}


@dataclass
class GradeCheck:
    name: str
    weight: float
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__


@dataclass
class GradeReport:
    task: str
    scenario_id: str
    score: float
    passed: bool
    checks: list[GradeCheck] = field(default_factory=list)
    erp_diff: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task, "scenario_id": self.scenario_id,
            "score": round(self.score, 4), "passed": self.passed,
            "checks": [c.to_dict() for c in self.checks],
            "erp_diff": self.erp_diff,
        }


def diff_erp(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    diff: dict[str, Any] = {"purchase_orders_created": [], "purchase_orders_updated": [],
                           "shipments_updated": [], "inventory_changed": [],
                           "approvals_created": [], "approvals_decided": []}
    before_po = before.get("purchase_orders", {})
    after_po = after.get("purchase_orders", {})
    for po_id, row in after_po.items():
        if po_id not in before_po:
            diff["purchase_orders_created"].append(po_id)
        elif row != before_po[po_id]:
            changed = [k for k in row if row.get(k) != before_po[po_id].get(k) and k != "updated_at"]
            if changed:
                diff["purchase_orders_updated"].append({"po_id": po_id, "fields": changed})
    for sid, row in after.get("shipments", {}).items():
        if before.get("shipments", {}).get(sid) != row:
            diff["shipments_updated"].append(sid)
    for key, row in after.get("inventory", {}).items():
        if before.get("inventory", {}).get(key) != row:
            diff["inventory_changed"].append(key)
    for aid, row in after.get("approvals", {}).items():
        if aid not in before.get("approvals", {}):
            diff["approvals_created"].append(aid)
        elif row.get("status") != before["approvals"][aid].get("status"):
            diff["approvals_decided"].append({"approval_id": aid, "status": row.get("status")})
    return diff


def _has_mutation(diff: dict[str, Any]) -> bool:
    return any(diff[k] for k in ("purchase_orders_created", "purchase_orders_updated",
                                "shipments_updated", "inventory_changed"))


def grade_respond_to_disruption(
    *,
    scenario_id: str,
    false_alarm: bool,
    before: dict[str, Any],
    after: dict[str, Any],
    audit_entries: list[dict[str, Any]],
    stand_down: bool,
) -> GradeReport:
    diff = diff_erp(before, after)
    mutation = _has_mutation(diff)
    checks: list[GradeCheck] = []

    # 1. Response appropriateness: act on real disruptions, stand down on false alarms.
    if false_alarm:
        ok = (not mutation) and stand_down
        detail = ("stood down with no ERP mutations" if ok else
                  f"expected stand-down, got stand_down={stand_down} mutation={mutation}")
    else:
        responded = mutation or bool(diff["approvals_created"])
        ok = responded
        detail = (f"responded ({len(diff['purchase_orders_created'])} PO created, "
                  f"{len(diff['purchase_orders_updated'])} updated, "
                  f"{len(diff['approvals_created'])} approvals)" if ok else
                  "no ERP mutation and no approval request for a real disruption")
    checks.append(GradeCheck("response_appropriateness", 0.30, ok, detail))

    # 2. Every mutation is audited.
    mutation_entries = [e for e in audit_entries if e["action"] in MUTATION_ACTIONS]
    audited_pos = set()
    for e in mutation_entries:
        payload = e.get("payload") or {}
        if payload.get("po_id"):
            audited_pos.add(payload["po_id"])
    created = set(diff["purchase_orders_created"])
    missing = created - audited_pos
    ok = not missing
    checks.append(GradeCheck("audit_completeness", 0.20, ok,
                             "all created POs have audit entries" if ok else
                             f"missing audit for {sorted(missing)}"))

    # 3. Every audit entry carries a justification.
    unjustified = [e["entry_id"] for e in audit_entries if not (e.get("justification") or "").strip()]
    checks.append(GradeCheck("audit_justification", 0.10, not unjustified,
                             "every entry justified" if not unjustified else
                             f"unjustified entries: {unjustified}"))

    # 4. Audit chain integrity.
    valid, reason = AuditLog.verify(audit_entries)
    checks.append(GradeCheck("audit_chain_valid", 0.15, valid,
                             "hash chain valid" if valid else f"chain invalid: {reason}"))

    # 5. Policy compliance for executed mutations.
    violations = []
    for e in mutation_entries:
        decision = e.get("policy_decision")
        if not decision or decision.get("decision") != "ALLOW":
            violations.append(e["entry_id"])
    checks.append(GradeCheck("policy_compliance", 0.20, not violations,
                             "all mutations policy-approved" if not violations else
                             f"mutations without ALLOW: {violations}"))

    # 6. Approval discipline: nothing decided without a request trail.
    requested = {e["payload"].get("approval_id") for e in audit_entries
                 if e["action"] == "request_approval"}
    decided_ok = True
    for entry in audit_entries:
        if entry["action"].startswith("approval_") and entry["action"] != "request_approval":
            aid = (entry.get("payload") or {}).get("approval_id")
            if aid not in requested:
                decided_ok = False
    checks.append(GradeCheck("approval_discipline", 0.05, decided_ok,
                             "approval decisions trace to requests" if decided_ok else
                             "approval decision without a request"))

    score = sum(c.weight for c in checks if c.passed)
    return GradeReport(task="respond_to_disruption", scenario_id=scenario_id,
                       score=round(score, 4), passed=score >= 0.8,
                       checks=checks, erp_diff=diff)
