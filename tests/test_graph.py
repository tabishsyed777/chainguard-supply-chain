def test_graph_shape(graph):
    stats = graph.stats()
    assert stats["nodes"] > 250
    assert stats["edges"] > 800
    assert stats["nodes_by_kind"]["Supplier"] == 20
    assert stats["nodes_by_kind"]["Order"] == 200
    assert stats["nodes_by_kind"]["Plant"] == 5


def test_orders_through_origin_port(graph, dataset):
    port = next(o["port_id"] for o in dataset["orders"])
    orders = graph.orders_through_ports([port])
    assert orders
    assert all(o["props"]["port_id"] == port or o["props"].get("gateway_port_id") == port
               for o in orders)


def test_orders_through_gateway_port(graph, dataset):
    gateways = {o["gateway_port_id"] for o in dataset["orders"]}
    assert gateways
    assert graph.orders_through_ports([sorted(gateways)[0]])


def test_orders_from_countries(graph, dataset):
    suppliers = {s["supplier_id"]: s for s in dataset["suppliers"]}
    orders = graph.orders_from_countries(["CN"])
    assert orders
    for o in orders:
        assert suppliers[o["props"]["supplier_id"]]["country_code"] == "CN"


def test_dependent_plant_parts(graph, dataset):
    po = dataset["orders"][0]["po_id"]
    deps = graph.dependent_plant_parts([po])
    assert deps
    assert all("plant_id" in d and "part_id" in d for d in deps)


def test_supplier_alternates_and_country_exclusion(graph, dataset):
    part = next(p for p in dataset["parts"]
                if len(graph.supplier_alternates(p["part_id"], approved_only=False)) > 1)
    alts = graph.supplier_alternates(part["part_id"], approved_only=False)
    countries = {a["props"]["country_code"] for a in alts}
    excluded = sorted(countries)[0]
    filtered = graph.supplier_alternates(part["part_id"], exclude_countries=[excluded],
                                        approved_only=False)
    assert len(filtered) < len(alts)
    assert all(a["props"]["country_code"] != excluded for a in filtered)


def test_recursive_traverse(graph):
    reach = graph.traverse(["CNSHA"], direction="out", max_depth=3)
    kinds = {r["kind"] for r in reach}
    assert "Country" in kinds
    # cycle protection: each node appears once
    ids = [r["id"] for r in reach]
    assert len(ids) == len(set(ids))


def test_orders_for_plant_part(graph, dataset):
    bom = dataset["bom"][0]
    orders = graph.orders_for_plant_part(bom["plant_id"], bom["part_id"])
    assert orders
    assert all(o["props"]["plant_id"] == bom["plant_id"] for o in orders)


def test_impact_subgraph_react_flow(graph, dataset):
    port = dataset["orders"][0]["port_id"]
    sub = graph.impact_subgraph([port], [], max_orders=5)
    assert sub["order_ids"]
    flow = graph.to_react_flow(sub)
    assert flow["nodes"] and all("position" in n for n in flow["nodes"])
    assert all("source" in e and "target" in e for e in flow["edges"])
