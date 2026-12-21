"""Policy engine: spend limits, approved vendors, sanctions, escalation.

Plain-Python rules are authoritative (OPA/Rego mirror in
``policy/chainguard.rego`` for deployments that run OPA). Every decision is a
:class:`PolicyDecision` that the executor records in the audit log.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .. import config
from .schemas import PolicyDecision


@dataclass
class PolicyRequest:
    action_type: str                 # create_po | expedite | reroute | reallocate
    amount: float
    vendor_id: str | None = None
    country: str | None = None
    role: str = "recovery_agent"
    justification: str = ""
    po_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class PolicyEngine:
    def __init__(
        self,
        approved_vendors: Iterable[str] | None = None,
        supplier_countries: dict[str, str] | None = None,
        role_limits: dict[str, float] | None = None,
        sanctioned: set[str] | None = None,
        restricted: set[str] | None = None,
        escalation_threshold: float = config.ESCALATION_THRESHOLD,
    ):
        self.approved_vendors = set(approved_vendors or [])
        self.supplier_countries = dict(supplier_countries or {})
        self.role_limits = dict(role_limits or config.ROLE_SPEND_LIMITS)
        self.sanctioned = set(sanctioned or config.SANCTIONED_COUNTRIES)
        self.restricted = set(restricted or config.RESTRICTED_COUNTRIES)
        self.escalation_threshold = escalation_threshold

    @classmethod
    def from_dataset(cls, dataset: dict[str, Any], **kwargs: Any) -> "PolicyEngine":
        approved = [s["supplier_id"] for s in dataset["suppliers"] if s.get("approved_vendor")]
        countries = {s["supplier_id"]: s["country_code"] for s in dataset["suppliers"]}
        return cls(approved_vendors=approved, supplier_countries=countries, **kwargs)

    # ------------------------------------------------------------------
    def evaluate(self, req: PolicyRequest) -> PolicyDecision:
        base = dict(amount=round(req.amount, 2), role=req.role, vendor_id=req.vendor_id,
                    country=req.country)
        if not req.justification.strip():
            return PolicyDecision(decision="DENY", rule_id="JUSTIFICATION_REQUIRED",
                                  reasons=["Every action needs a written justification."], **base)
        if req.country and req.country in self.sanctioned:
            return PolicyDecision(
                decision="DENY", rule_id="SANCTIONS_COUNTRY",
                reasons=[f"Country {req.country} is on the sanctioned list; no new commitments."],
                **base)
        if req.country and req.country in self.restricted:
            return PolicyDecision(
                decision="ESCALATE", rule_id="RESTRICTED_COUNTRY",
                reasons=[f"Country {req.country} is restricted; compliance review required."],
                requires_approval=True, **base)
        if req.vendor_id and req.vendor_id not in self.approved_vendors:
            return PolicyDecision(
                decision="DENY", rule_id="VENDOR_NOT_APPROVED",
                reasons=[f"Vendor {req.vendor_id} is not on the approved-vendor list."], **base)
        limit = self.role_limits.get(req.role)
        if limit is not None and req.amount > limit:
            return PolicyDecision(
                decision="ESCALATE", rule_id="ROLE_SPEND_LIMIT",
                reasons=[f"Amount ${req.amount:,.0f} exceeds the {req.role} limit of ${limit:,.0f}."],
                limit=limit, requires_approval=True, **base)
        if req.amount > self.escalation_threshold:
            return PolicyDecision(
                decision="ESCALATE", rule_id="ESCALATION_THRESHOLD",
                reasons=[f"Amount ${req.amount:,.0f} exceeds the ${self.escalation_threshold:,.0f} "
                         "auto-approval threshold; human approval required."],
                limit=self.escalation_threshold, requires_approval=True, **base)
        return PolicyDecision(decision="ALLOW", rule_id="WITHIN_LIMITS",
                              reasons=["Within role limit, approved vendor, no sanctions hit."],
                              limit=limit, **base)

    def evaluate_all(self, requests: Iterable[PolicyRequest]) -> list[PolicyDecision]:
        return [self.evaluate(r) for r in requests]
