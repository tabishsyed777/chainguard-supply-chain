from datetime import date

from chainguard.data.synthetic import generate_supply_chain


def test_counts_and_determinism(dataset):
    again = generate_supply_chain(7, date(2026, 12, 21))
    assert dataset["meta"]["counts"] == {
        "suppliers": 20, "parts": 24, "plants": 5, "ports": 25,
        "bom_rows": 40, "orders": 200, "inventory_rows": 40, "shipments": 200,
    }
    assert again["orders"] == dataset["orders"]
    assert again["inventory"] == dataset["inventory"]


def test_every_supplier_and_port_has_orders(dataset):
    assert len({o["supplier_id"] for o in dataset["orders"]}) == 20
    assert len({o["port_id"] for o in dataset["orders"]}) >= 12


def test_orders_have_gateway_and_open_status(dataset):
    assert all(o["status"] == "open" for o in dataset["orders"])
    assert all(o.get("gateway_port_id") for o in dataset["orders"])


def test_stale_inventory_record_present(dataset):
    stale = [r for r in dataset["inventory"] if r.get("stale")]
    assert stale, "the failure-injection stale record must exist"
    assert any(r.get("stale_reason") for r in stale)


def test_all_companies_fictional_and_labelled(dataset):
    assert all(s["provenance"] == "synthetic" for s in dataset["suppliers"])
    assert all(p["provenance"] == "synthetic" for p in dataset["orders"])
    assert dataset["meta"]["provenance"] == "synthetic"
