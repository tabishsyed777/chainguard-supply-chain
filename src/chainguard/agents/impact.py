"""Impact agent: graph traversal → affected orders → stock-outs → revenue at risk.

All economics are computed deterministically. The agent only uses the graph for
entity selection; the projection is a day-by-day inventory simulation.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

from .. import config
from ..graph.store import GraphStore
from ..util import clamp, parse_date
from .schemas import AffectedOrder, ImpactReport, SignalAssessment, StockoutProjection

InventoryLookup = Callable[[str, str], dict[str, Any] | None]


class ImpactAgent:
    def __init__(self, dataset: dict[str, Any], graph: GraphStore,
                 inventory_lookup: InventoryLookup | None = None):
        self.dataset = dataset
        self.graph = graph
        self.inventory_lookup = inventory_lookup
        self.ports = {p["port_id"]: p for p in dataset["ports"]}
        self.plants = {p["plant_id"]: p for p in dataset["plants"]}
        self.orders = {o["po_id"]: o for o in dataset["orders"]}
        self.inventory = {(r["plant_id"], r["part_id"]): r for r in dataset["inventory"]}
        self.bom = {(r["plant_id"], r["part_id"]): r for r in dataset["bom"]}

    # ------------------------------------------------------------------
    def analyze(self, signal: SignalAssessment, task_id: str = "",
                reference_date: date | None = None) -> ImpactReport:
        today = reference_date or config.today()
        if signal.stand_down:
            return ImpactReport(
                task_id=task_id, assumptions=["Signal stood down; no impact analysis performed."],
            )
        order_rows = self._affected_orders(signal)
        delay_by_po = self._delays(signal, order_rows, today)
        affected: list[AffectedOrder] = []
        for row in order_rows:
            po = row["props"]
            delay = delay_by_po[row["id"]]
            eta = parse_date(po["eta_date"])
            arrival = max(eta, today) + timedelta(days=delay)
            affected.append(AffectedOrder(
                po_id=row["id"], supplier_id=po["supplier_id"], part_id=po["part_id"],
                plant_id=po["plant_id"], port_id=po["port_id"], qty=po["qty"],
                value=po["value"], due_date=po["due_date"], eta_date=po["eta_date"],
                projected_arrival=arrival.isoformat(), delay_days=delay,
                priority=po.get("priority", "normal"),
                reason=f"{signal.event_type} at {','.join(signal.ports) or ','.join(signal.countries)}",
            ))

        stockouts, quality, refreshed = self._stockouts(affected, delay_by_po, today)
        plant_risk: dict[str, StockoutProjection] = {}
        for s in stockouts:
            if s.days_at_risk <= 0:
                continue
            current = plant_risk.get(s.plant_id)
            if current is None or s.days_at_risk > current.days_at_risk:
                plant_risk[s.plant_id] = s
        revenue_at_risk = sum(s.daily_revenue * s.days_at_risk for s in plant_risk.values())
        order_value = sum(a.value for a in affected)
        assumptions = [
            f"Port delay = severity x {config.PORT_DELAY_PER_SEVERITY} days, scaled by port congestion.",
            f"Horizon {config.HORIZON_DAYS} days; stock-out when on-hand < safety stock.",
            "Revenue at risk = plant daily revenue x days from first stock-out to horizon end.",
            "Only open purchase orders are considered.",
        ]
        if refreshed:
            quality.append(f"{refreshed} stale inventory record(s) refreshed from ERP.")
        return ImpactReport(
            task_id=task_id, affected_orders=sorted(affected, key=lambda a: a.due_date),
            stockouts=stockouts, revenue_at_risk=round(revenue_at_risk, 2),
            order_value_at_risk=round(order_value, 2),
            plants_at_risk=sorted(plant_risk), data_quality=quality,
            assumptions=assumptions,
        )

    # ------------------------------------------------------------------
    def _affected_orders(self, signal: SignalAssessment) -> list[dict[str, Any]]:
        rows: dict[str, dict[str, Any]] = {}
        if signal.ports:
            for r in self.graph.orders_through_ports(signal.ports):
                rows[r["id"]] = r
        if signal.countries:
            for r in self.graph.orders_from_countries(signal.countries):
                rows[r["id"]] = r
        return [r for r in rows.values() if r["props"].get("status") == "open"]

    def _delays(self, signal: SignalAssessment, rows: list[dict[str, Any]],
                today: date) -> dict[str, int]:
        port_ids = {r["props"]["port_id"] for r in rows}
        congestion = [self.ports[p].get("congestion_index", 0.3)
                      for p in port_ids if p in self.ports]
        congestion_factor = 0.6 + 0.8 * (sum(congestion) / len(congestion) if congestion else 0.3)
        base = signal.severity * config.PORT_DELAY_PER_SEVERITY * congestion_factor
        if signal.event_type == "sanctions":
            base = max(base, 12.0)
        elif signal.event_type in ("port_strike", "weather"):
            base *= 1.1
        delay = int(round(clamp(base, 0, config.HORIZON_DAYS)))
        out = {}
        for r in rows:
            po = r["props"]
            slack = (parse_date(po["due_date"]) - today).days
            extra = 2 if slack < 5 else 0
            out[r["id"]] = max(0, delay + extra)
        return out

    def _inventory_for(self, plant_id: str, part_id: str,
                       quality: list[str]) -> tuple[dict[str, Any], bool]:
        row = self.inventory.get((plant_id, part_id), {"on_hand": 0, "safety_stock": 0,
                                                       "last_updated": ""})
        stale = bool(row.get("stale")) or self._age_days(row) > 14
        refreshed = False
        if stale and self.inventory_lookup is not None:
            fresh = self.inventory_lookup(plant_id, part_id)
            if fresh is not None:
                row = fresh
                refreshed = True
        if stale:
            quality.append(
                f"Stale inventory record {plant_id}/{part_id} (last updated "
                f"{row.get('last_updated', 'unknown')}); "
                + ("refreshed from ERP." if refreshed else "conservative 85% haircut applied.")
            )
        if stale and not refreshed:
            row = {**row, "on_hand": int(row.get("on_hand", 0) * 0.85)}
        return row, stale

    @staticmethod
    def _age_days(row: dict[str, Any]) -> int:
        try:
            return (config.today() - parse_date(row["last_updated"])).days
        except (KeyError, ValueError):
            return 0

    def _stockouts(self, affected: list[AffectedOrder], delay_by_po: dict[str, int],
                   today: date) -> tuple[list[StockoutProjection], list[str], int]:
        quality: list[str] = []
        pairs: set[tuple[str, str]] = {(a.plant_id, a.part_id) for a in affected}
        for dep in self.graph.dependent_plant_parts([a.po_id for a in affected]):
            pairs.add((dep["plant_id"], dep["part_id"]))
        # inbound orders per plant/part: (delayed day, baseline day, qty)
        inbound: dict[tuple[str, str], list[tuple[int, int, int]]] = {}
        for po in self.orders.values():
            if po["status"] != "open":
                continue
            key = (po["plant_id"], po["part_id"])
            if key not in pairs:
                continue
            eta = max(parse_date(po["eta_date"]), today)
            delay = delay_by_po.get(po["po_id"], 0)
            inbound.setdefault(key, []).append(
                (max(0, (eta + timedelta(days=delay) - today).days), max(0, (eta - today).days),
                 po["qty"]))

        projections: list[StockoutProjection] = []
        refreshed = 0
        for plant_id, part_id in sorted(pairs):
            inv, stale = self._inventory_for(plant_id, part_id, quality)
            if stale and self.inventory_lookup is not None:
                refreshed += 1
            bom = self.bom.get((plant_id, part_id), {})
            usage = int(bom.get("daily_usage", 0)) or 1
            on_hand = int(inv.get("on_hand", 0))
            safety = int(inv.get("safety_stock", 0))
            rows = inbound.get((plant_id, part_id), [])
            delayed_first = self._first_stockout(on_hand, safety, usage, rows, 0)
            baseline_first = self._first_stockout(on_hand, safety, usage, rows, 1)
            delayed_risk = (config.HORIZON_DAYS - delayed_first) if delayed_first is not None else 0
            baseline_risk = (config.HORIZON_DAYS - baseline_first) if baseline_first is not None else 0
            incremental = max(0, delayed_risk - baseline_risk)
            plant = self.plants[plant_id]
            projections.append(StockoutProjection(
                plant_id=plant_id, part_id=part_id,
                stockout_date=(today + timedelta(days=delayed_first)).isoformat()
                if delayed_first is not None and incremental > 0 else None,
                days_at_risk=incremental,
                daily_revenue=plant["daily_revenue"],
                revenue_at_risk=round(plant["daily_revenue"] * incremental, 2),
                on_hand=int(inv.get("on_hand", 0)), daily_usage=usage,
                stale_record=stale,
            ))
        return projections, quality, refreshed

    @staticmethod
    def _first_stockout(on_hand: int, safety: int, usage: int,
                        rows: list[tuple[int, int, int]], day_index: int) -> int | None:
        inbound: dict[int, int] = {}
        for row in rows:
            inbound[row[day_index]] = inbound.get(row[day_index], 0) + row[2]
        for d in range(config.HORIZON_DAYS + 1):
            on_hand += inbound.get(d, 0)
            on_hand -= usage
            if on_hand < safety:
                return d
        return None
