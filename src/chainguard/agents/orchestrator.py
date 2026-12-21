"""LangGraph orchestration of the disruption-response pipeline.

signal → (stand down | impact) → options → negotiate → policy → execute

Failures are injected through :class:`FaultInjector` (conflicting news,
unresponsive supplier, stale inventory, tool timeout) and surfaced in the task
result and audit log.
"""

from __future__ import annotations

from datetime import date
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from .. import config
from ..erp.store import ERPService
from ..faults import FaultInjector, ToolTimeout
from ..graph.store import GraphStore
from ..util import parse_date
from .executor import ExecutorAgent
from .impact import ImpactAgent
from .llm import get_llm
from .negotiator import NegotiatorAgent
from .options import OptionsAgent
from .policy import PolicyEngine, PolicyRequest
from .schemas import (ImpactReport, NegotiationResult, PortfolioSolution,
                      RecoveryOption, SignalAssessment, TaskResult)
from .signal import SignalAgent


class PipelineState(TypedDict, total=False):
    task_id: str
    seed: int
    scenario_id: str
    reference_date: str
    events: list[dict[str, Any]]
    feed_meta: dict[str, Any]
    signal: dict[str, Any]
    impact: dict[str, Any]
    options: list[dict[str, Any]]
    portfolios: list[dict[str, Any]]
    selected: dict[str, Any]
    negotiations: list[dict[str, Any]]
    policy: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    stand_down: bool
    errors: list[str]
    faults: dict[str, Any]


class ChainGuardPipeline:
    def __init__(self, dataset: dict[str, Any], graph: GraphStore, erp: ERPService,
                 seed: int = 7, faults: FaultInjector | None = None,
                 policy: PolicyEngine | None = None, llm=None):
        self.dataset = dataset
        self.graph = graph
        self.erp = erp
        self.seed = seed
        self.faults = faults or FaultInjector()
        self.policy = policy or PolicyEngine.from_dataset(dataset)
        self.signal_agent = SignalAgent(dataset)
        self.impact_agent = ImpactAgent(dataset, graph, inventory_lookup=erp.get_inventory)
        self.options_agent = OptionsAgent(dataset, graph, seed=seed,
                                          authorize=self._authorize_option)
        self.negotiator = NegotiatorAgent(llm=llm if llm is not None else get_llm(),
                                         faults=self.faults, seed=seed)
        self.executor = ExecutorAgent(erp, self.policy)
        self.orders = {o["po_id"]: o for o in dataset["orders"]}
        self.suppliers = {s["supplier_id"]: s for s in dataset["suppliers"]}
        self.ports = {p["port_id"]: p for p in dataset["ports"]}
        self.graph_def = self._build()

    def _authorize_option(self, opt: RecoveryOption) -> bool:
        order = self.orders[opt.po_id]
        supplier_id = opt.supplier_id or order["supplier_id"]
        supplier = self.suppliers[supplier_id]
        country = opt.country_code or supplier["country_code"]
        amount = (opt.cost if opt.kind != "alt_supplier"
                  else (opt.qty or order["qty"]) * (opt.unit_price or order["unit_price"]))
        decision = self.policy.evaluate(PolicyRequest(
            action_type=opt.kind, amount=amount, vendor_id=supplier_id, country=country,
            role="recovery_agent", justification=f"feasibility check for {opt.option_id}",
            po_id=opt.po_id))
        return decision.decision == "ALLOW"

    # ------------------------------------------------------------------
    def _build(self):
        builder = StateGraph(PipelineState)
        builder.add_node("signal", self._signal_node)
        builder.add_node("impact", self._impact_node)
        builder.add_node("options", self._options_node)
        builder.add_node("negotiate", self._negotiate_node)
        builder.add_node("execute", self._execute_node)
        builder.add_node("stand_down", self._stand_down_node)
        builder.add_edge(START, "signal")
        builder.add_conditional_edges("signal", self._after_signal,
                                      {"impact": "impact", "stand_down": "stand_down"})
        builder.add_conditional_edges("impact", self._after_impact,
                                      {"options": "options", "stand_down": "stand_down"})
        builder.add_conditional_edges("options", self._after_options,
                                      {"negotiate": "negotiate", "stand_down": "stand_down"})
        builder.add_edge("negotiate", "execute")
        builder.add_edge("execute", END)
        builder.add_edge("stand_down", END)
        return builder.compile()

    # ------------------------------------------------------------------
    def run(self, task_id: str, events: list[dict[str, Any]],
            feed_meta: dict[str, Any] | None = None,
            scenario_id: str = "") -> TaskResult:
        initial: PipelineState = {
            "task_id": task_id, "seed": self.seed, "scenario_id": scenario_id,
            "reference_date": self.dataset["meta"]["reference_date"],
            "events": events, "feed_meta": feed_meta or {},
            "errors": [], "faults": self.faults.as_dict(),
        }
        final = self.graph_def.invoke(initial)
        return TaskResult(
            task_id=task_id, seed=self.seed, scenario_id=scenario_id,
            signal=SignalAssessment(**final["signal"]) if final.get("signal") else None,
            impact=ImpactReport(**final["impact"]) if final.get("impact") else None,
            options=[RecoveryOption(**o) for o in final.get("options", [])],
            portfolios=[PortfolioSolution(**p) for p in final.get("portfolios", [])],
            selected_portfolio=(PortfolioSolution(**final["selected"])
                                if final.get("selected") else None),
            negotiations=[NegotiationResult(**n) for n in final.get("negotiations", [])],
            policy=final.get("policy", []), actions=final.get("actions", []),
            stand_down=bool(final.get("stand_down")), errors=final.get("errors", []),
            faults={**(final.get("faults") or {}), **self.faults.as_dict()},
        )

    # ------------------------------------------------------------------
    # nodes
    # ------------------------------------------------------------------
    def _signal_node(self, state: PipelineState) -> dict[str, Any]:
        errors = list(state.get("errors", []))
        feed_meta = dict(state.get("feed_meta", {}))
        if self.faults.tool_timeout:
            try:
                self.faults.maybe_timeout("gdelt_fetch")
            except ToolTimeout as exc:
                errors.append(f"tool timeout: {exc}; falling back to cached events")
                feed_meta["source"] = (feed_meta.get("source") or "live") + "→cached-fallback"
                self.erp.audit.append(
                    task_id=state["task_id"], actor="recovery_agent",
                    action="tool_timeout_fallback",
                    payload={"tool": "gdelt_fetch", "fallback": "cached events"},
                    justification=("Event feed timed out; the pipeline continued on the "
                                   "last cached event set rather than failing the task."),
                )
        signal = self.signal_agent.analyze(state["events"], task_id=state["task_id"],
                                          feed_meta=feed_meta)
        return {"signal": signal.model_dump(), "errors": errors, "feed_meta": feed_meta}

    def _after_signal(self, state: PipelineState) -> str:
        sig = SignalAssessment(**state["signal"])
        return "stand_down" if sig.stand_down else "impact"

    def _impact_node(self, state: PipelineState) -> dict[str, Any]:
        sig = SignalAssessment(**state["signal"])
        impact = self.impact_agent.analyze(
            sig, task_id=state["task_id"], reference_date=parse_date(state["reference_date"]))
        return {"impact": impact.model_dump()}

    def _after_impact(self, state: PipelineState) -> str:
        impact = ImpactReport(**state["impact"])
        return "options" if impact.affected_orders else "stand_down"

    def _options_node(self, state: PipelineState) -> dict[str, Any]:
        impact = ImpactReport(**state["impact"])
        signal = SignalAssessment(**state["signal"])
        options = self.options_agent.generate(
            impact, signal, reference_date=parse_date(state["reference_date"]))
        portfolios, selected = self.options_agent.optimize(options)
        return {"options": [o.model_dump() for o in options],
                "portfolios": [p.model_dump() for p in portfolios],
                "selected": selected.model_dump() if selected else None}

    def _after_options(self, state: PipelineState) -> str:
        return "negotiate" if state.get("selected") else "stand_down"

    def _negotiate_node(self, state: PipelineState) -> dict[str, Any]:
        selected = PortfolioSolution(**state["selected"])
        chosen = [RecoveryOption(**o) for o in state["options"]
                  if o["option_id"] in set(selected.option_ids)]
        results: list[NegotiationResult] = []
        alt = [o for o in chosen if o.kind == "alt_supplier"]
        # Shortlist: negotiated alternates are procurement candidates even when the
        # cost optimiser leaves them out of the executing portfolio.
        if len(alt) < 3:
            chosen_ids = {o.option_id for o in alt}
            pool = sorted(
                [RecoveryOption(**o) for o in state["options"]
                 if o["kind"] == "alt_supplier" and o["option_id"] not in chosen_ids],
                key=lambda o: o.cost,
            )
            seen_suppliers = {o.supplier_id for o in alt}
            for candidate in pool:
                if candidate.supplier_id in seen_suppliers:
                    continue
                alt.append(candidate)
                seen_suppliers.add(candidate.supplier_id)
                if len(alt) >= 3:
                    break
        for opt in alt[:3]:
            order = self.orders[opt.po_id]
            supplier = self.suppliers[opt.supplier_id or order["supplier_id"]]
            res = self.negotiator.negotiate(
                opt, order, supplier, required_date=parse_date(order["due_date"]))
            results.append(res)
        return {"negotiations": [r.model_dump() for r in results]}

    def _execute_node(self, state: PipelineState) -> dict[str, Any]:
        selected = PortfolioSolution(**state["selected"])
        options = [RecoveryOption(**o) for o in state["options"]]
        negotiations = [NegotiationResult(**n) for n in state.get("negotiations", [])]
        actions, decisions = self.executor.execute(
            task_id=state["task_id"], options=options, portfolio=selected,
            negotiations=negotiations, orders=self.orders, suppliers=self.suppliers,
            ports=self.ports, reference_date=parse_date(state["reference_date"]),
        )
        return {"actions": [a.model_dump() for a in actions],
                "policy": [d.model_dump() for d in decisions]}

    def _stand_down_node(self, state: PipelineState) -> dict[str, Any]:
        sig = SignalAssessment(**state["signal"]) if state.get("signal") else None
        impact = ImpactReport(**state["impact"]) if state.get("impact") else None
        reason = (sig.rationale if sig and sig.stand_down else
                  "No open purchase orders are affected; standing down.")
        self.erp.audit.append(
            task_id=state["task_id"], actor="recovery_agent", action="stand_down",
            payload={"event_type": sig.event_type if sig else None,
                     "severity": sig.severity if sig else None,
                     "affected_orders": len(impact.affected_orders) if impact else 0},
            justification=f"Stand-down decision: {reason}",
        )
        return {"stand_down": True}
