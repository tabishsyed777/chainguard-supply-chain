"""Options agent: recovery generation + MILP optimisation + Pareto selection.

Candidate actions per affected order: expedite, reroute, alternate supplier,
reallocate stock, or do nothing. A PuLP model (HiGHS/CBC) picks one option per
order under a budget and risk cap; several objective weightings produce a
Pareto frontier over (cost, delay, risk).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from .. import config
from ..graph.store import GraphStore
from ..util import clamp, parse_date, seeded_rng
from .schemas import (ImpactReport, PortfolioSolution, RecoveryOption,
                      SignalAssessment)

try:  # pragma: no cover - import guard
    import pulp
    _HAS_PULP = True
except Exception:  # pragma: no cover
    pulp = None  # type: ignore
    _HAS_PULP = False

BUDGET = 220_000.0
RISK_CAP = 0.40


class OptionsAgent:
    def __init__(self, dataset: dict[str, Any], graph: GraphStore, seed: int = 7,
                 authorize=None):
        self.dataset = dataset
        self.graph = graph
        self.seed = seed
        self.authorize = authorize
        self.orders = {o["po_id"]: o for o in dataset["orders"]}
        self.parts = {p["part_id"]: p for p in dataset["parts"]}
        self.plants = {p["plant_id"]: p for p in dataset["plants"]}
        self.suppliers = {s["supplier_id"]: s for s in dataset["suppliers"]}
        self.ports = {p["port_id"]: p for p in dataset["ports"]}
        self.inventory = {(r["plant_id"], r["part_id"]): r for r in dataset["inventory"]}
        self.rng = seeded_rng(seed, "options")

    # ------------------------------------------------------------------
    def generate(self, impact: ImpactReport, signal: SignalAssessment,
                 reference_date: date | None = None) -> list[RecoveryOption]:
        today = reference_date or config.today()
        out: list[RecoveryOption] = []
        for affected in impact.affected_orders:
            po = self.orders[affected.po_id]
            part = self.parts[po["part_id"]]
            out.append(RecoveryOption(
                option_id=f"OPT-{po['po_id']}-NONE", po_id=po["po_id"], kind="do_nothing",
                label=f"Accept {affected.delay_days}d delay on {po['po_id']}",
                supplier_id=po["supplier_id"], cost=0.0,
                delay_days=float(affected.delay_days), risk=0.55,
                details={"reason": "no intervention"},
            ))
            # expedite
            exp_cost = po["value"] * config.EXPEDITE_FEE_PCT + config.EXPEDITE_FLAT_FEE
            out.append(RecoveryOption(
                option_id=f"OPT-{po['po_id']}-EXP", po_id=po["po_id"], kind="expedite",
                label=f"Expedite {po['po_id']} ({po['priority']})",
                supplier_id=po["supplier_id"], cost=round(exp_cost, 2),
                delay_days=float(max(0, affected.delay_days - 8)), risk=0.12,
                details={"mode": "air/priority", "original_eta": po["eta_date"]},
            ))
            # reroute
            alt_port = self._alternate_port(po["port_id"], po["plant_id"])
            if alt_port:
                out.append(RecoveryOption(
                    option_id=f"OPT-{po['po_id']}-RRT", po_id=po["po_id"], kind="reroute",
                    label=f"Reroute {po['po_id']} via {alt_port}",
                    supplier_id=po["supplier_id"], cost=config.REROUTE_FEE + 400.0,
                    delay_days=float(max(0, affected.delay_days - 4)), risk=0.18,
                    details={"new_port": alt_port, "old_port": po["port_id"]},
                ))
            # alternate supplier
            exclude = set(signal.countries) | {self.ports[p]["country_code"]
                                               for p in signal.ports if p in self.ports}
            alts = self.graph.supplier_alternates(po["part_id"], exclude_countries=exclude)[:2]
            for alt in alts:
                alt_price = part["base_unit_cost"] * alt["props"]["price_index"] * 1.03
                cost = po["qty"] * alt_price - po["value"] + config.ALT_SUPPLIER_SWITCH_FEE
                remaining = max(0, (parse_date(po["due_date"]) - today).days)
                alt_delay = max(0, alt["props"]["lead_time_days"] - remaining + 2)
                out.append(RecoveryOption(
                    option_id=f"OPT-{po['po_id']}-ALT-{alt['id']}", po_id=po["po_id"],
                    kind="alt_supplier", label=f"Switch {po['po_id']} to {alt['label']}",
                    supplier_id=alt["id"], country_code=alt["props"]["country_code"],
                    unit_price=round(alt_price, 2), qty=po["qty"],
                    cost=round(max(cost, 0.0), 2), delay_days=float(alt_delay),
                    risk=round(1 - alt["props"]["reliability"], 3),
                    lead_time_days=alt["props"]["lead_time_days"],
                    details={"alt_supplier": alt["label"], "country": alt["props"]["country_code"],
                             "unit_price": round(alt_price, 2)},
                ))
            # reallocate inventory from another plant
            source = self._reallocation_source(po["part_id"], po["plant_id"])
            if source:
                qty, src_plant, surplus = source
                out.append(RecoveryOption(
                    option_id=f"OPT-{po['po_id']}-REA", po_id=po["po_id"], kind="reallocate",
                    label=f"Reallocate {qty}u of {part['name']} from {src_plant}",
                    supplier_id=po["supplier_id"],
                    cost=round(config.REALLOCATE_FEE + config.REALLOCATE_PER_UNIT * qty, 2),
                    delay_days=2.0, risk=0.08,
                    details={"from_plant": src_plant, "qty": qty, "surplus": surplus},
                ))
        # derive arrival, lateness and service per option
        for opt in out:
            po = self.orders[opt.po_id]
            eta = max(parse_date(po["eta_date"]), today)
            if opt.kind == "alt_supplier":
                arrival = today + timedelta(days=int(opt.lead_time_days or 7) + 1)
                opt.delay_days = float(max(0, (arrival - eta).days))
            elif opt.kind == "reallocate":
                arrival = today + timedelta(days=int(opt.delay_days))
            else:
                arrival = eta + timedelta(days=opt.delay_days)
            due = parse_date(po["due_date"])
            opt.lateness_days = float(max(0, (arrival - due).days))
            opt.on_time = arrival <= due
            opt.details["projected_arrival"] = arrival.isoformat()
        return out

    def _alternate_port(self, port_id: str, plant_id: str) -> str | None:
        plant = self.plants[plant_id]
        candidates = [plant["nearest_port"], "USLAX", "USNYC", "USSAV", "USHOU", "USOAK"]
        current = self.ports.get(port_id, {})
        for cand in candidates:
            if cand != port_id and cand in self.ports:
                return cand
        return None

    def _reallocation_source(self, part_id: str, plant_id: str) -> tuple[int, str, int] | None:
        best = None
        for (pid, part), row in self.inventory.items():
            if part != part_id or pid == plant_id:
                continue
            surplus = int(row["on_hand"] - row["safety_stock"] * 1.5)
            if surplus > 20 and (best is None or surplus > best[2]):
                best = (min(surplus, 200), pid, surplus)
        return best

    # ------------------------------------------------------------------
    def _executable(self, opt: RecoveryOption) -> bool:
        return True if self.authorize is None else bool(self.authorize(opt))

    def optimize(self, options: list[RecoveryOption]) -> tuple[list[PortfolioSolution], PortfolioSolution | None]:
        if not options:
            return [], None
        by_po: dict[str, list[RecoveryOption]] = {}
        for opt in options:
            by_po.setdefault(opt.po_id, []).append(opt)
        # The autonomous agent may only select actions it is authorised to execute;
        # over-limit options remain available to the approval workflow.
        by_po = {
            po: ([o for o in opts if self._executable(o)]
                 or [o for o in opts if o.kind == "do_nothing"] or opts)
            for po, opts in by_po.items()
        }
        solutions: list[PortfolioSolution] = []
        solutions.append(self._single_choice(by_po, lambda opts: min(opts, key=lambda o: o.cost), "min-cost-per-order"))
        solutions.append(self._single_choice(by_po, lambda opts: min(opts, key=lambda o: o.delay_days), "min-delay-per-order"))
        solutions.append(self._single_choice(by_po, lambda opts: min(opts, key=lambda o: o.risk), "min-risk-per-order"))
        solutions.append(self._single_choice(by_po, lambda opts: min(opts, key=lambda o: o.cost + 900 * o.delay_days), "greedy-balanced"))
        strategies = {
            "milp-cost": {"cost": 1.0, "delay": 0.02, "risk": 0.05},
            "milp-speed": {"cost": 0.0005, "delay": 1.0, "risk": 0.1},
            "milp-risk": {"cost": 0.0005, "delay": 0.1, "risk": 1.0},
            "milp-balanced": {"cost": 0.45, "delay": 0.40, "risk": 0.15},
            "milp-service": {"cost": 0.2, "delay": 0.7, "risk": 0.1},
        }
        for name, weights in strategies.items():
            sol = self._solve_milp(by_po, name, weights)
            if sol is not None:
                solutions.append(sol)
        # de-duplicate by option set
        unique: dict[tuple[str, ...], PortfolioSolution] = {}
        for sol in solutions:
            key = tuple(sorted(sol.option_ids))
            if key not in unique:
                unique[key] = sol
        final = self._pareto(list(unique.values()))
        # Selection policy: best service within budget, then lowest risk, then cost.
        feasible = [s for s in final if s.total_cost <= BUDGET] or final
        balanced = sorted(feasible, key=lambda s: (-s.service_score, s.avg_risk, s.total_cost))[0]
        return final, balanced

    def _single_choice(self, by_po, chooser, strategy: str) -> PortfolioSolution:
        chosen: list[RecoveryOption] = []
        used_sources: set[tuple[str, str]] = set()
        for po, opts in by_po.items():
            pick = chooser(opts)
            if pick.kind == "reallocate":
                key = (pick.details.get("from_plant", ""), self.orders[po]["part_id"])
                if key in used_sources:
                    pick = min((o for o in opts if o.kind == "expedite"), key=lambda o: o.cost)
                else:
                    used_sources.add(key)
            chosen.append(pick)
        return self._metrics(strategy, chosen)

    def _metrics(self, strategy: str, chosen: list[RecoveryOption]) -> PortfolioSolution:
        cost = sum(c.cost for c in chosen)
        delay = sum(c.lateness_days for c in chosen)
        risk = sum(c.risk for c in chosen) / len(chosen) if chosen else 0.0
        service = sum(1 for c in chosen if c.on_time) / len(chosen) if chosen else 0.0
        return PortfolioSolution(strategy=strategy, option_ids=[c.option_id for c in chosen],
                                 total_cost=round(cost, 2), total_delay=round(delay, 2),
                                 avg_risk=round(risk, 3), service_score=round(service, 3))

    def _solve_milp(self, by_po: dict[str, list[RecoveryOption]], name: str,
                    weights: dict[str, float]) -> PortfolioSolution | None:
        if not _HAS_PULP:
            return None
        prob = pulp.LpProblem(f"chainguard_{name}", pulp.LpMinimize)
        x: dict[str, pulp.LpVariable] = {}
        for po, opts in by_po.items():
            for opt in opts:
                safe = re.sub(r"[^A-Za-z0-9_]", "_", opt.option_id)
                x[opt.option_id] = prob.add_variable(f"x_{safe}", cat="Binary")
        max_cost = max((o.cost for o in sum(by_po.values(), [])), default=1) * len(by_po) or 1
        max_delay = max((o.lateness_days for o in sum(by_po.values(), [])), default=1) * len(by_po) or 1
        prob += pulp.lpSum(
            (weights["cost"] * o.cost / max_cost + weights["delay"] * o.lateness_days / max_delay
             + weights["risk"] * o.risk) * x[o.option_id]
            for opts in by_po.values() for o in opts
        )
        for po, opts in by_po.items():
            prob += pulp.lpSum(x[o.option_id] for o in opts) == 1
        # a reallocation source can only be drained once
        realloc_groups: dict[tuple[str, str], list[RecoveryOption]] = {}
        for opts in by_po.values():
            for o in opts:
                if o.kind == "reallocate":
                    key = (o.details.get("from_plant", ""), self.orders[o.po_id]["part_id"])
                    realloc_groups.setdefault(key, []).append(o)
        for group in realloc_groups.values():
            surplus = max(int(o.details.get("surplus", 0)) for o in group)
            prob += pulp.lpSum(int(o.details.get("qty", 0)) * x[o.option_id]
                               for o in group) <= surplus
        prob += pulp.lpSum(o.cost * x[o.option_id] for opts in by_po.values() for o in opts) <= BUDGET
        prob += pulp.lpSum(o.risk * x[o.option_id] for opts in by_po.values() for o in opts) <= RISK_CAP * len(by_po)
        if name == "milp-service":
            service_vars = {}
            for po, opts in by_po.items():
                y = prob.add_variable(f"svc_{re.sub(r'[^A-Za-z0-9_]', '_', po)}", cat="Binary")
                service_vars[po] = y
                prob += y <= pulp.lpSum((1 if o.on_time else 0) * x[o.option_id] for o in opts)
            prob += pulp.lpSum(service_vars.values()) >= len(by_po) * 0.7
        try:
            stats = prob.solve(pulp.HiGHS(msg=False))
        except Exception:
            try:
                stats = prob.solve(pulp.PULP_CBC_CMD(msg=False))
            except Exception:
                return None
        if not getattr(stats, "has_solution", False):
            return None
        chosen_by_po = {}
        for po, opts in by_po.items():
            chosen = next((o for o in opts if x[o.option_id].value() == 1), opts[0])
            chosen_by_po[po] = chosen
        return self._metrics(name, list(chosen_by_po.values()))

    @staticmethod
    def _dominates(a: PortfolioSolution, b: PortfolioSolution) -> bool:
        av = (a.total_cost, a.total_delay, a.avg_risk)
        bv = (b.total_cost, b.total_delay, b.avg_risk)
        return all(x <= y + 1e-9 for x, y in zip(av, bv)) and any(x < y - 1e-9 for x, y in zip(av, bv))

    def _pareto(self, sols: list[PortfolioSolution]) -> list[PortfolioSolution]:
        out = []
        for s in sols:
            if not any(self._dominates(o, s) for o in sols if o is not s):
                s.pareto = True
                out.append(s)
        if not out:
            out = sorted(sols, key=self._composite)[:1]
            out[0].pareto = True
        return out

    @staticmethod
    def _composite(s: PortfolioSolution) -> float:
        return clamp(s.total_cost / 250_000) * 0.4 + clamp(s.total_delay / 250) * 0.4 + s.avg_risk * 0.2

    def chosen_options(self, options: list[RecoveryOption],
                       portfolio: PortfolioSolution) -> list[RecoveryOption]:
        ids = set(portfolio.option_ids)
        return [o for o in options if o.option_id in ids]
