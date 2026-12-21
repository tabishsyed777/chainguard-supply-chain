from datetime import date

from chainguard.agents.impact import ImpactAgent
from chainguard.agents.options import BUDGET, OptionsAgent
from chainguard.agents.signal import SignalAgent

REF = date(2026, 12, 21)


def _impact(dataset, graph, erp, by_id):
    signal = SignalAgent(dataset).analyze(by_id["SCN-01"].events)
    return signal, ImpactAgent(dataset, graph, erp.get_inventory).analyze(signal, reference_date=REF)


def test_generates_candidate_kinds(dataset, graph, erp, by_id):
    signal, impact = _impact(dataset, graph, erp, by_id)
    options = OptionsAgent(dataset, graph, seed=7).generate(impact, signal, reference_date=REF)
    kinds = {o.kind for o in options}
    assert {"do_nothing", "expedite"} <= kinds
    assert len(options) > len(impact.affected_orders)


def test_optimize_pareto_and_selected_within_budget(dataset, graph, erp, by_id):
    signal, impact = _impact(dataset, graph, erp, by_id)
    agent = OptionsAgent(dataset, graph, seed=7)
    options = agent.generate(impact, signal, reference_date=REF)
    portfolios, selected = agent.optimize(options)
    assert portfolios and selected
    assert selected in portfolios
    assert selected.total_cost <= BUDGET
    assert all(p.pareto for p in portfolios)


def test_pareto_front_has_no_dominance(dataset, graph, erp, by_id):
    signal, impact = _impact(dataset, graph, erp, by_id)
    agent = OptionsAgent(dataset, graph, seed=7)
    options = agent.generate(impact, signal, reference_date=REF)
    portfolios, _ = agent.optimize(options)
    for a in portfolios:
        for b in portfolios:
            if a is not b:
                assert not agent._dominates(b, a)


def test_authorize_blocks_alt_supplier(dataset, graph, erp, by_id):
    signal, impact = _impact(dataset, graph, erp, by_id)
    agent = OptionsAgent(dataset, graph, seed=7, authorize=lambda o: o.kind != "alt_supplier")
    options = agent.generate(impact, signal, reference_date=REF)
    by_id_opt = {o.option_id: o for o in options}
    portfolios, _ = agent.optimize(options)
    assert portfolios
    for p in portfolios:
        assert all(by_id_opt[oid].kind != "alt_supplier" for oid in p.option_ids)


def test_deterministic_selection(dataset, graph, erp, by_id):
    signal, impact = _impact(dataset, graph, erp, by_id)
    outs = []
    for _ in range(2):
        agent = OptionsAgent(dataset, graph, seed=7)
        options = agent.generate(impact, signal, reference_date=REF)
        _, selected = agent.optimize(options)
        outs.append(tuple(selected.option_ids))
    assert outs[0] == outs[1]
