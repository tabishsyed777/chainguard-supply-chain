"""Structured outputs shared by the agent pipeline (Pydantic v2)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(extra="allow")


class EventCluster(_Base):
    cluster_id: str
    event_ids: list[str]
    event_type: str
    ports: list[str] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    severity: float
    credibility: float
    conflicting: bool = False
    resolved: bool = False
    rationale: str = ""


class SignalAssessment(_Base):
    task_id: str = ""
    event_type: str
    severity: float
    credibility: float
    confidence: float
    ports: list[str] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    event_ids: list[str] = Field(default_factory=list)
    clusters: list[EventCluster] = Field(default_factory=list)
    conflicting: bool = False
    stand_down: bool = False
    headline: str = ""
    rationale: str = ""
    provenance: str = "real"


class AffectedOrder(_Base):
    po_id: str
    supplier_id: str
    part_id: str
    plant_id: str
    port_id: str
    qty: int
    value: float
    due_date: str
    eta_date: str
    projected_arrival: str
    delay_days: int
    priority: str = "normal"
    reason: str = ""


class StockoutProjection(_Base):
    plant_id: str
    part_id: str
    stockout_date: str | None
    days_at_risk: int
    daily_revenue: float
    revenue_at_risk: float
    on_hand: int
    daily_usage: int
    stale_record: bool = False


class ImpactReport(_Base):
    task_id: str = ""
    affected_orders: list[AffectedOrder] = Field(default_factory=list)
    stockouts: list[StockoutProjection] = Field(default_factory=list)
    revenue_at_risk: float = 0.0
    order_value_at_risk: float = 0.0
    plants_at_risk: list[str] = Field(default_factory=list)
    data_quality: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    provenance: str = "derived"


class RecoveryOption(_Base):
    option_id: str
    po_id: str
    kind: Literal["do_nothing", "expedite", "reroute", "alt_supplier", "reallocate"]
    label: str
    supplier_id: str | None = None
    country_code: str | None = None
    unit_price: float | None = None
    qty: int | None = None
    cost: float
    delay_days: float
    risk: float
    lateness_days: float = 0.0
    on_time: bool = True
    lead_time_days: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class PortfolioSolution(_Base):
    strategy: str
    option_ids: list[str]
    total_cost: float
    total_delay: float
    avg_risk: float
    service_score: float
    pareto: bool = False


class PolicyDecision(_Base):
    decision: Literal["ALLOW", "DENY", "ESCALATE"]
    rule_id: str
    reasons: list[str] = Field(default_factory=list)
    amount: float = 0.0
    limit: float | None = None
    role: str = "recovery_agent"
    vendor_id: str | None = None
    country: str | None = None
    requires_approval: bool = False


class NegotiationTurn(_Base):
    round: int
    speaker: Literal["buyer", "supplier", "system"]
    message: str
    unit_price: float | None = None
    qty: int | None = None
    delivery_date: str | None = None


class NegotiationResult(_Base):
    po_id: str
    supplier_id: str
    personality: Literal["rigid", "flexible", "opportunistic"] = "flexible"
    rounds: int = 0
    agreed: bool = False
    final_price: float | None = None
    final_qty: int | None = None
    delivery_date: str | None = None
    opening_ask: float | None = None
    opening_offer: float | None = None
    reservation_price: float | None = None
    savings_pct: float = 0.0
    transcript: list[NegotiationTurn] = Field(default_factory=list)
    timeout: bool = False
    rationale: str = ""


class ExecutedAction(_Base):
    action_id: str
    kind: str
    po_id: str | None = None
    option_id: str | None = None
    amount: float = 0.0
    status: Literal["executed", "escalated", "denied", "failed"] = "executed"
    policy_rule: str = ""
    justification: str = ""
    erp_ref: str | None = None
    audit_id: str | None = None


class TaskResult(_Base):
    task_id: str
    seed: int
    scenario_id: str = ""
    signal: SignalAssessment | None = None
    impact: ImpactReport | None = None
    options: list[RecoveryOption] = Field(default_factory=list)
    portfolios: list[PortfolioSolution] = Field(default_factory=list)
    selected_portfolio: PortfolioSolution | None = None
    negotiations: list[NegotiationResult] = Field(default_factory=list)
    policy: list[PolicyDecision] = Field(default_factory=list)
    actions: list[ExecutedAction] = Field(default_factory=list)
    stand_down: bool = False
    errors: list[str] = Field(default_factory=list)
    faults: dict[str, Any] = Field(default_factory=dict)
