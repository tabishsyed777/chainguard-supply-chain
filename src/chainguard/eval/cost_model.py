"""One deterministic cost model shared by the agent and both baselines.

total cost = action spend + late-delivery penalties + *incremental* lost-margin
penalty from stock-outs (relative to a no-event baseline). Service level is the
share of affected orders arriving by their due date.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from .. import config


@dataclass
class StrategyOutcome:
    strategy: str
    total_cost: float
    action_cost: float
    late_penalty: float
    stockout_penalty: float
    service_level: float | None
    orders_on_time: int
    orders_affected: int
    policy_violations: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


def _d(v: str) -> date:
    return date.fromisoformat(v[:10])


def _plant_stockout_penalty(dataset: dict[str, Any], inventory: list[dict[str, Any]],
                           arrivals: dict[str, date], today: date, horizon: int) -> float:
    plants = {p["plant_id"]: p for p in dataset["plants"]}
    inv = {(r["plant_id"], r["part_id"]): r for r in inventory}
    plant_first: dict[str, int] = {}
    for row in dataset["bom"]:
        key = (row["plant_id"], row["part_id"])
        state = inv.get(key)
        if not state:
            continue
        on_hand = int(state["on_hand"])
        safety = int(state["safety_stock"])
        usage = int(row["daily_usage"]) or 1
        inbound: dict[int, int] = {}
        for o in dataset["orders"]:
            if o["status"] != "open" or (o["plant_id"], o["part_id"]) != key:
                continue
            day = max((arrivals.get(o["po_id"], max(_d(o["eta_date"]), today)) - today).days, 0)
            inbound[day] = inbound.get(day, 0) + int(o["qty"])
        for d in range(horizon + 1):
            on_hand += inbound.get(d, 0)
            on_hand -= usage
            if on_hand < safety:
                plant_first[row["plant_id"]] = min(plant_first.get(row["plant_id"], d), d)
                break
    return sum(plants[p]["daily_revenue"] * (horizon - d) * config.STOCKOUT_LOST_MARGIN
               for p, d in plant_first.items())


def simulate_strategy(
    strategy: str,
    dataset: dict[str, Any],
    inventory: list[dict[str, Any]],
    arrival_by_po: dict[str, date],
    action_cost: float,
    affected_po_ids: list[str],
    today: date,
    policy_violations: int = 0,
    horizon: int = 30,
) -> StrategyOutcome:
    orders = {o["po_id"]: o for o in dataset["orders"]}
    arrivals = {po: arrival_by_po.get(po, max(_d(o["eta_date"]), today))
                for po, o in orders.items()}

    late_penalty = 0.0
    on_time = 0
    for po in affected_po_ids:
        o = orders[po]
        lateness = max(0, (arrivals[po] - _d(o["due_date"])).days)
        late_penalty += lateness * config.LATE_PENALTY_PER_DAY
        if lateness == 0:
            on_time += 1

    baseline_arrivals = {po: max(_d(o["eta_date"]), today) for po, o in orders.items()}
    baseline_penalty = _plant_stockout_penalty(dataset, inventory, baseline_arrivals, today, horizon)
    strategy_penalty = _plant_stockout_penalty(dataset, inventory, arrivals, today, horizon)
    stockout_penalty = max(0.0, strategy_penalty - baseline_penalty)

    service = (on_time / len(affected_po_ids)) if affected_po_ids else None
    return StrategyOutcome(
        strategy=strategy,
        total_cost=round(action_cost + late_penalty + stockout_penalty, 2),
        action_cost=round(action_cost, 2),
        late_penalty=round(late_penalty, 2),
        stockout_penalty=round(stockout_penalty, 2),
        service_level=None if service is None else round(service, 3),
        orders_on_time=on_time, orders_affected=len(affected_po_ids),
        policy_violations=policy_violations,
    )
