from datetime import date, timedelta

from chainguard.agents.impact import ImpactAgent
from chainguard.agents.signal import SignalAgent
from chainguard.eval.truth import compute_truth

REF = date(2026, 12, 21)


def _impact(dataset, graph, erp, events):
    signal = SignalAgent(dataset).analyze(events)
    return signal, ImpactAgent(dataset, graph, erp.get_inventory).analyze(
        signal, reference_date=REF)


def test_affected_orders_match_direct_truth(dataset, graph, erp, by_id):
    scenario = by_id["SCN-01"]
    signal, impact = _impact(dataset, graph, erp, scenario.events)
    truth = compute_truth(dataset, erp.inventory(), scenario.port_id and [scenario.port_id] or [],
                          scenario.country_code and [scenario.country_code] or [], 0.8, REF)
    assert {a.po_id for a in impact.affected_orders} == set(truth.affected_orders)
    assert impact.revenue_at_risk > 0
    assert impact.order_value_at_risk > 0


def test_revenue_is_incremental(dataset, graph, erp, by_id):
    _, impact = _impact(dataset, graph, erp, by_id["SCN-01"].events)
    max_possible = sum(p["daily_revenue"] for p in dataset["plants"]) * 30
    assert 0 <= impact.revenue_at_risk <= max_possible


def test_stand_down_impact_empty(dataset, graph, erp, by_id):
    signal, impact = _impact(dataset, graph, erp, by_id["SCN-15"].events)
    assert signal.stand_down
    assert impact.affected_orders == []
    assert impact.revenue_at_risk == 0


def test_stale_inventory_refreshed_from_erp(dataset, graph, erp):
    stale = next(r for r in dataset["inventory"] if r.get("stale"))
    agent = ImpactAgent(dataset, graph, erp.get_inventory)
    quality = []
    row, is_stale = agent._inventory_for(stale["plant_id"], stale["part_id"], quality)
    fresh = erp.get_inventory(stale["plant_id"], stale["part_id"])
    assert is_stale
    assert row["on_hand"] == fresh["on_hand"]
    assert any("refreshed" in q.lower() for q in quality)


def test_stale_without_erp_uses_haircut(dataset, graph):
    stale = next(r for r in dataset["inventory"] if r.get("stale"))
    agent = ImpactAgent(dataset, graph, inventory_lookup=None)
    quality = []
    row, is_stale = agent._inventory_for(stale["plant_id"], stale["part_id"], quality)
    assert is_stale
    assert row["on_hand"] < stale["on_hand"]
    assert any("haircut" in q.lower() for q in quality)
