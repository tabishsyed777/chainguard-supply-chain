"""Evaluation: 20 scenarios x 3 seeds, agent vs two baselines."""

from __future__ import annotations

import statistics
from datetime import date, timedelta
from typing import Any

from .. import config
from ..agents.orchestrator import ChainGuardPipeline
from ..agents.policy import PolicyEngine, PolicyRequest
from ..data.synthetic import generate_supply_chain, load_supply_chain, save_supply_chain
from ..erp.store import ERPService
from ..faults import FaultInjector
from ..graph.store import build_graph_for_seed
from ..util import parse_date, write_json
from .baselines import always_expedite, rule_based
from .cost_model import simulate_strategy
from .scenarios import Scenario, build_scenarios
from .truth import TruthImpact, compute_truth

TRUTH_SEVERITY = {
    "port_strike": 0.80, "weather": 0.80, "sanctions": 0.80,
    "supplier_incident": 0.70, "congestion": 0.55,
}


def ensure_dataset(seed: int, reference_date: date) -> dict[str, Any]:
    base = config.seed_dir(seed)
    if not (base / "meta.json").exists():
        ds = generate_supply_chain(seed, reference_date)
        save_supply_chain(ds)
    return load_supply_chain(seed)


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b) if (a | b) else 1.0


def impact_metrics(res, truth: TruthImpact, today: date) -> dict[str, Any]:
    pred_orders = {a.po_id for a in res.impact.affected_orders} if res.impact else set()
    truth_orders = set(truth.affected_orders)
    jacc = _jaccard(pred_orders, truth_orders)
    pred_stock = {}
    if res.impact:
        pred_stock = {f"{s.plant_id}/{s.part_id}": parse_date(s.stockout_date)
                      for s in res.impact.stockouts if s.stockout_date}
    truth_stock = {k: parse_date(v) for k, v in truth.stockout_dates.items()}
    keys = set(pred_stock) | set(truth_stock)
    missing = today + timedelta(days=config.HORIZON_DAYS)
    mae = (statistics.mean(abs((pred_stock.get(k, missing) - truth_stock.get(k, missing)).days)
                          for k in keys) if keys else 0.0)
    date_score = max(0.0, 1 - mae / 15)
    pred_rev = res.impact.revenue_at_risk if res.impact else 0.0
    truth_rev = truth.revenue_at_risk
    rev_score = 1.0 if max(pred_rev, truth_rev) == 0 else max(0.0, 1 - abs(pred_rev - truth_rev) / max(truth_rev, 1))
    accuracy = 0.6 * jacc + 0.25 * date_score + 0.15 * rev_score
    predicted_false_alarm = bool(res.stand_down or not pred_orders)
    return {
        "jaccard": round(jacc, 3), "stockout_mae_days": round(mae, 2),
        "date_score": round(date_score, 3), "revenue_score": round(rev_score, 3),
        "accuracy": round(accuracy, 3),
        "predicted_orders": len(pred_orders), "truth_orders": len(truth_orders),
        "predicted_false_alarm": predicted_false_alarm,
        "predicted_revenue_at_risk": round(pred_rev, 2),
        "truth_revenue_at_risk": round(truth_rev, 2),
    }


def _agent_plan(res, dataset: dict[str, Any], truth: TruthImpact, today: date,
                policy: PolicyEngine) -> tuple[dict[str, date], float, int]:
    orders = {o["po_id"]: o for o in dataset["orders"]}
    suppliers = {s["supplier_id"]: s for s in dataset["suppliers"]}
    options = {o.option_id: o for o in res.options}
    arrival = {po: max(parse_date(o["eta_date"]), today) for po, o in orders.items()}
    for po in truth.affected_orders:
        arrival[po] = max(parse_date(orders[po]["eta_date"]), today) + timedelta(
            days=truth.delay_by_po.get(po, 0))
    action_cost = 0.0
    violations = 0
    neg_by_po = {n.po_id: n for n in res.negotiations if n.agreed}
    for action in res.actions:
        opt = options.get(action.option_id or "")
        if action.status != "executed" or opt is None:
            continue
        order = orders[opt.po_id]
        # Evaluate the action's *effect* against the real event delay, so the
        # comparison measures recovery decisions rather than severity estimates.
        eta = max(parse_date(order["eta_date"]), today)
        truth_delay = truth.delay_by_po.get(opt.po_id, 0)
        if opt.kind == "expedite":
            arrival[opt.po_id] = min(arrival[opt.po_id], eta + timedelta(days=max(0, truth_delay - 8)))
        elif opt.kind == "reroute":
            arrival[opt.po_id] = min(arrival[opt.po_id], eta + timedelta(days=max(0, truth_delay - 4)))
        elif opt.kind == "reallocate":
            arrival[opt.po_id] = min(arrival[opt.po_id], today + timedelta(days=2))
        else:
            projected = opt.details.get("projected_arrival")
            if projected:
                arrival[opt.po_id] = min(arrival[opt.po_id], parse_date(projected))
        if opt.kind == "alt_supplier":
            neg = neg_by_po.get(opt.po_id)
            unit = neg.final_price if (neg and neg.final_price) else (opt.unit_price or order["unit_price"])
            qty = opt.qty or order["qty"]
            action_cost += max(0.0, qty * unit - order["value"] + config.ALT_SUPPLIER_SWITCH_FEE)
        else:
            action_cost += opt.cost
        sup_id = opt.supplier_id or order["supplier_id"]
        sup = suppliers[sup_id]
        decision = policy.evaluate(PolicyRequest(
            action_type=action.kind, amount=action.amount, vendor_id=sup_id,
            country=sup["country_code"], role="recovery_agent",
            justification=action.justification or "agent action", po_id=opt.po_id))
        if decision.decision != "ALLOW":
            violations += 1
    return arrival, round(action_cost, 2), violations


def evaluate_scenario(seed: int, scenario: Scenario, dataset: dict[str, Any], graph,
                      policy: PolicyEngine, reference_date: date) -> dict[str, Any]:
    today = reference_date
    erp = ERPService(":memory:")
    erp.seed(dataset, reference_date)
    inventory_before = erp.inventory()
    faults = FaultInjector(seed=seed, **scenario.faults)
    pipeline = ChainGuardPipeline(dataset, graph, erp, seed=seed, faults=faults, policy=policy)
    task_id = f"TASK-{seed}-{scenario.scenario_id}"
    res = pipeline.run(task_id, scenario.events, {"source": "scenario-fixture"},
                       scenario_id=scenario.scenario_id)

    severity = 0.0 if scenario.false_alarm else TRUTH_SEVERITY.get(scenario.kind, 0.6)
    if scenario.false_alarm:
        truth = TruthImpact()
    else:
        truth = compute_truth(
            dataset, inventory_before, [scenario.port_id] if scenario.port_id else [],
            [scenario.country_code] if scenario.country_code else [], severity, today)
    im = impact_metrics(res, truth, today)
    arrival, action_cost, violations = _agent_plan(res, dataset, truth, today, policy)
    agent_outcome = simulate_strategy(
        "agent", dataset, inventory_before, arrival, action_cost, truth.affected_orders,
        today, policy_violations=violations)

    base_outcomes = {}
    for name, fn in (("always_expedite", always_expedite), ("rule_based", rule_based)):
        plan = fn(dataset, truth, severity, policy, today)
        base_outcomes[name] = simulate_strategy(
            name, dataset, inventory_before, plan.arrival_by_po, plan.action_cost,
            truth.affected_orders, today, policy_violations=plan.policy_violations)

    deals = [n for n in res.negotiations if n.agreed]
    savings = [n.savings_pct for n in deals]
    dollar_savings = sum((n.opening_ask - n.final_price) * (n.final_qty or 0)
                         for n in deals if n.opening_ask and n.final_price)
    return {
        "scenario_id": scenario.scenario_id, "name": scenario.name, "kind": scenario.kind,
        "false_alarm": scenario.false_alarm, "faults": scenario.faults,
        "signal": {
            "event_type": res.signal.event_type if res.signal else None,
            "severity": res.signal.severity if res.signal else None,
            "ports": res.signal.ports if res.signal else [],
            "countries": res.signal.countries if res.signal else [],
            "conflicting": res.signal.conflicting if res.signal else False,
            "stand_down": res.stand_down,
        },
        "agent": {**agent_outcome.to_dict(), **im,
                  "false_alarm_correct": im["predicted_false_alarm"] == scenario.false_alarm,
                  "negotiation_savings_pct": round(statistics.mean(savings), 4) if savings else None,
                  "negotiation_dollar_savings": round(dollar_savings, 2),
                  "negotiated_deals": len(deals),
                  "executed_actions": sum(1 for a in res.actions if a.status == "executed"),
                  "escalated_actions": sum(1 for a in res.actions if a.status == "escalated"),
                  "created_pos": sum(1 for a in res.actions
                                     if a.kind == "alt_supplier" and a.status == "executed")},
        "baselines": {k: v.to_dict() for k, v in base_outcomes.items()},
        "truth": {"affected_orders": len(truth.affected_orders),
                  "order_value": truth.order_value,
                  "revenue_at_risk": truth.revenue_at_risk},
        "audit_ok": erp.verify_audit()[0],
    }


def evaluate_seed(seed: int, reference_date: date | None = None,
                  scenario_limit: int | None = None) -> dict[str, Any]:
    ref = reference_date or config.today()
    dataset = ensure_dataset(seed, ref)
    today = parse_date(dataset["meta"]["reference_date"])
    graph = build_graph_for_seed(seed, dataset)
    policy = PolicyEngine.from_dataset(dataset)
    scenarios = build_scenarios(dataset)
    if scenario_limit:
        scenarios = scenarios[:scenario_limit]
    rows = [evaluate_scenario(seed, sc, dataset, graph, policy, today) for sc in scenarios]
    summary = summarize(rows)
    summary["seed"] = seed
    return {"seed": seed, "reference_date": today.isoformat(),
            "rows": rows, "summary": summary}


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def mean(values):
        vals = [v for v in values if v is not None]
        return round(statistics.mean(vals), 4) if vals else None

    agent = [r["agent"] for r in rows]
    always = [r["baselines"]["always_expedite"] for r in rows]
    rule = [r["baselines"]["rule_based"] for r in rows]
    agent_cost = sum(a["total_cost"] for a in agent)
    always_cost = sum(a["total_cost"] for a in always)
    rule_cost = sum(a["total_cost"] for a in rule)
    savings = [a["negotiation_savings_pct"] for a in agent if a["negotiation_savings_pct"] is not None]
    return {
        "scenarios": len(rows),
        "false_alarm_accuracy": mean(a["false_alarm_correct"] for a in agent),
        "false_positive": sum(1 for r in rows if r["false_alarm"] and not r["agent"]["predicted_false_alarm"]),
        "false_negative": sum(1 for r in rows if not r["false_alarm"] and r["agent"]["predicted_false_alarm"]),
        "impact_accuracy": mean(a["accuracy"] for a in agent),
        "impact_jaccard": mean(a["jaccard"] for a in agent),
        "stockout_mae_days": mean(a["stockout_mae_days"] for a in agent),
        "agent_cost": round(agent_cost, 2),
        "always_expedite_cost": round(always_cost, 2),
        "rule_based_cost": round(rule_cost, 2),
        "cost_vs_always_pct": round((agent_cost - always_cost) / always_cost * 100, 2) if always_cost else 0.0,
        "cost_vs_rule_pct": round((agent_cost - rule_cost) / rule_cost * 100, 2) if rule_cost else 0.0,
        "agent_service": mean(a["service_level"] for a in agent),
        "always_expedite_service": mean(a["service_level"] for a in always),
        "rule_based_service": mean(a["service_level"] for a in rule),
        "policy_violations": sum(a["policy_violations"] for a in agent),
        "policy_violations_always": sum(a["policy_violations"] for a in always),
        "policy_violations_rule": sum(a["policy_violations"] for a in rule),
        "negotiation_savings_pct": round(statistics.mean(savings), 4) if savings else None,
        "negotiation_dollar_savings": round(sum(a["negotiation_dollar_savings"] for a in agent), 2),
        "negotiated_deals": sum(a["negotiated_deals"] for a in agent),
        "executed_actions": sum(a["executed_actions"] for a in agent),
        "escalated_actions": sum(a["escalated_actions"] for a in agent),
        "created_pos": sum(a["created_pos"] for a in agent),
        "audit_ok": all(r["audit_ok"] for r in rows),
    }


def run_eval(seeds: tuple[int, ...] = config.EVAL_SEEDS,
             reference_date: date | None = None,
             scenario_limit: int | None = None) -> dict[str, Any]:
    reports = [evaluate_seed(s, reference_date, scenario_limit) for s in seeds]
    summaries = [r["summary"] for r in reports]
    keys = ["false_alarm_accuracy", "impact_accuracy", "impact_jaccard", "stockout_mae_days",
            "agent_cost", "always_expedite_cost", "rule_based_cost", "cost_vs_always_pct",
            "cost_vs_rule_pct", "agent_service", "always_expedite_service",
            "rule_based_service", "policy_violations", "negotiation_savings_pct",
            "negotiation_dollar_savings", "negotiated_deals", "created_pos"]
    aggregate = {}
    for k in keys:
        vals = [s[k] for s in summaries if s.get(k) is not None]
        if not vals:
            aggregate[k] = None
        elif k in ("agent_cost", "always_expedite_cost", "rule_based_cost",
                   "negotiation_dollar_savings", "negotiated_deals", "created_pos"):
            aggregate[k] = round(sum(vals), 2)
        else:
            aggregate[k] = round(statistics.mean(vals), 4)
    aggregate["seeds"] = list(seeds)
    aggregate["policy_violations_total"] = sum(s["policy_violations"] for s in summaries)
    aggregate["audit_ok"] = all(s["audit_ok"] for s in summaries)
    report = {"seeds": list(seeds), "per_seed": summaries, "aggregate": aggregate}
    config.EVAL_DIR.mkdir(parents=True, exist_ok=True)
    write_json(config.EVAL_DIR / "report.json", {**report, "runs": reports})
    (config.EVAL_DIR / "report.md").write_text(render_markdown(report))
    return report


def render_markdown(report: dict[str, Any]) -> str:
    agg = report["aggregate"]
    lines = ["# ChainGuard evaluation", "",
             f"Seeds: {', '.join(map(str, report['seeds']))}  |  20 scenarios per seed "
             "(14 disruptions, 6 false alarms)", "",
             "| Metric | Agent | Always expedite | Rule-based |",
             "|---|---:|---:|---:|",
             f"| Total cost (sum) | ${agg['agent_cost']:,.0f} | ${agg['always_expedite_cost']:,.0f} | ${agg['rule_based_cost']:,.0f} |",
             f"| Cost vs always-expedite | {agg['cost_vs_always_pct']:+.1f}% | — | — |",
             f"| Cost vs rule-based | {agg['cost_vs_rule_pct']:+.1f}% | — | — |",
             f"| Service level | {agg['agent_service']:.1%} | {agg['always_expedite_service']:.1%} | {agg['rule_based_service']:.1%} |",
             f"| Policy violations | {agg['policy_violations']} | — | — |",
             "",
             f"- False-alarm handling accuracy: **{agg['false_alarm_accuracy']:.1%}**",
             f"- Impact-analysis accuracy vs computed truth: **{agg['impact_accuracy']:.1%}** "
             f"(order Jaccard {agg['impact_jaccard']:.1%}, stock-out MAE {agg['stockout_mae_days']:.1f}d)",
             f"- Negotiation savings vs opening offer: **{agg['negotiation_savings_pct']:.1%}** "
             f"(${agg['negotiation_dollar_savings']:,.0f} across {agg['negotiated_deals']} deals)",
             f"- ERP purchase orders created: {agg['created_pos']}",
             f"- Audit chain valid: {agg['audit_ok']}",
             ""]
    for s in report["per_seed"]:
        lines.append(f"Seed {s['seed']}: agent ${s['agent_cost']:,.0f} vs always ${s['always_expedite_cost']:,.0f} "
                     f"/ rule ${s['rule_based_cost']:,.0f}; service {s['agent_service']:.1%}; "
                     f"impact {s['impact_accuracy']:.1%}; false-alarm {s['false_alarm_accuracy']:.1%}")
    return "\n".join(lines) + "\n"
