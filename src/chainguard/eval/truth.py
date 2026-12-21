"""Independent ground truth for impact analysis.

This module deliberately does NOT import the impact agent. Orders are selected
by direct matching on the raw dataset and stock-outs are simulated with a
separate, straightforward day loop. It is the reference the agent is scored
against.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any


@dataclass
class TruthImpact:
    affected_orders: list[str] = field(default_factory=list)
    order_value: float = 0.0
    stockout_dates: dict[str, str] = field(default_factory=dict)  # plant/part -> date
    revenue_at_risk: float = 0.0
    delay_by_po: dict[str, int] = field(default_factory=dict)
    port_ids: list[str] = field(default_factory=list)
    country_codes: list[str] = field(default_factory=list)


def _d(value: str) -> date:
    return date.fromisoformat(value[:10])


def compute_truth(
    dataset: dict[str, Any],
    inventory: list[dict[str, Any]],
    port_ids: list[str],
    country_codes: list[str],
    severity: float,
    today: date,
    horizon: int = 30,
) -> TruthImpact:
    ports = {p["port_id"]: p for p in dataset["ports"]}
    suppliers = {s["supplier_id"]: s for s in dataset["suppliers"]}
    plants = {p["plant_id"]: p for p in dataset["plants"]}

    avg_congestion = 0.3
    touched = [ports[p]["congestion_index"] for p in port_ids if p in ports]
    if touched:
        avg_congestion = sum(touched) / len(touched)
    delay = int(round(max(0.0, min(30.0, severity * 14 * (0.6 + 0.8 * avg_congestion)))))

    affected: list[str] = []
    order_value = 0.0
    for o in dataset["orders"]:
        if o["status"] != "open":
            continue
        country = suppliers[o["supplier_id"]]["country_code"]
        if (o["port_id"] in port_ids or o.get("gateway_port_id") in port_ids
                or country in country_codes):
            affected.append(o["po_id"])
            order_value += o["value"]

    delay_by_po = {po: delay for po in affected}
    arrival: dict[str, date] = {}
    for o in dataset["orders"]:
        if o["status"] != "open":
            continue
        eta = max(_d(o["eta_date"]), today)
        arrival[o["po_id"]] = eta + timedelta(days=delay if o["po_id"] in affected else 0)

    inv = {(r["plant_id"], r["part_id"]): r for r in inventory}

    def first_stockout(on_hand: int, safety: int, usage: int,
                       inbound: dict[int, int]) -> int | None:
        for d in range(horizon + 1):
            on_hand += inbound.get(d, 0)
            on_hand -= usage
            if on_hand < safety:
                return d
        return None

    stockout_dates: dict[str, str] = {}
    plant_inc: dict[str, int] = {}
    for row in dataset["bom"]:
        key = (row["plant_id"], row["part_id"])
        state = inv.get(key)
        if not state:
            continue
        inbound_delayed: dict[int, int] = {}
        inbound_base: dict[int, int] = {}
        for o in dataset["orders"]:
            if o["status"] != "open" or (o["plant_id"], o["part_id"]) != key:
                continue
            day = max((arrival[o["po_id"]] - today).days, 0)
            inbound_delayed[day] = inbound_delayed.get(day, 0) + int(o["qty"])
            base_day = max((max(_d(o["eta_date"]), today) - today).days, 0)
            inbound_base[base_day] = inbound_base.get(base_day, 0) + int(o["qty"])
        usage = int(row["daily_usage"]) or 1
        hand, safety = int(state["on_hand"]), int(state["safety_stock"])
        delayed = first_stockout(hand, safety, usage, inbound_delayed)
        baseline = first_stockout(hand, safety, usage, inbound_base)
        if delayed is None:
            continue
        delayed_risk = horizon - delayed
        baseline_risk = (horizon - baseline) if baseline is not None else 0
        incremental = max(0, delayed_risk - baseline_risk)
        if incremental <= 0:
            continue
        stockout_dates[f"{key[0]}/{key[1]}"] = (today + timedelta(days=delayed)).isoformat()
        plant_inc[row["plant_id"]] = max(plant_inc.get(row["plant_id"], 0), incremental)

    revenue = sum(plants[p]["daily_revenue"] * days for p, days in plant_inc.items())
    return TruthImpact(affected_orders=sorted(set(affected)), order_value=round(order_value, 2),
                       stockout_dates=stockout_dates, revenue_at_risk=round(revenue, 2),
                       delay_by_po=delay_by_po,
                       port_ids=list(port_ids), country_codes=list(country_codes))
