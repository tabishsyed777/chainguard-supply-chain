from datetime import date, timedelta

from chainguard.agents.negotiator import NegotiatorAgent
from chainguard.agents.schemas import RecoveryOption
from chainguard.faults import FaultInjector


def _option():
    return RecoveryOption(option_id="OPT-1", po_id="PO-10000", kind="alt_supplier",
                          label="switch", supplier_id="SUP-002", unit_price=100.0,
                          qty=100, cost=10_000, delay_days=3, risk=0.1)


def _supplier():
    return {"supplier_id": "SUP-002", "name": "Test Supplier", "lead_time_days": 20}


def _order():
    return {"unit_price": 100.0, "qty": 100}


def test_personalities_bounded_by_rounds_and_reservation():
    for persona in ("rigid", "flexible", "opportunistic"):
        res = NegotiatorAgent(seed=3).negotiate(
            _option(), _order(), _supplier(), date.today() + timedelta(days=20),
            personality=persona)
        assert res.personality == persona
        assert res.rounds <= 6
        if res.agreed:
            assert res.final_price is not None
            assert res.final_price <= res.reservation_price + 1e-9
            expected = (res.opening_ask - res.final_price) / res.opening_ask
            assert abs(res.savings_pct - expected) < 1e-3


def test_opening_ask_above_buyer_offer():
    res = NegotiatorAgent(seed=1).negotiate(_option(), _order(), _supplier(),
                                           date.today() + timedelta(days=20),
                                           personality="flexible")
    assert res.opening_ask > res.opening_offer


def test_unresponsive_supplier_aborts():
    faults = FaultInjector(unresponsive_supplier=True)
    res = NegotiatorAgent(faults=faults, seed=1).negotiate(
        _option(), _order(), _supplier(), date.today() + timedelta(days=20),
        personality="flexible")
    assert res.timeout
    assert not res.agreed


def test_max_rounds_respected():
    res = NegotiatorAgent(max_rounds=2, seed=1).negotiate(
        _option(), _order(), _supplier(), date.today() + timedelta(days=20),
        personality="rigid")
    assert res.rounds <= 2


def test_personality_is_stable_for_supplier():
    a = NegotiatorAgent(seed=5).negotiate(_option(), _order(), _supplier(),
                                         date.today() + timedelta(days=20))
    b = NegotiatorAgent(seed=5).negotiate(_option(), _order(), _supplier(),
                                         date.today() + timedelta(days=20))
    assert a.personality == b.personality
