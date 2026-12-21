import os
from datetime import date

import pytest

os.environ.setdefault("CHAINGUARD_TODAY", "2026-12-21")

from chainguard.data.synthetic import generate_supply_chain  # noqa: E402
from chainguard.erp.store import ERPService  # noqa: E402
from chainguard.eval.scenarios import build_scenarios  # noqa: E402
from chainguard.graph.store import GraphStore  # noqa: E402

REF = date(2026, 12, 21)


@pytest.fixture(scope="session")
def dataset():
    return generate_supply_chain(7, REF)


@pytest.fixture
def graph(dataset, tmp_path):
    store = GraphStore(tmp_path / "graph.sqlite")
    store.build_from_dataset(dataset)
    yield store
    store.close()


@pytest.fixture
def erp(dataset):
    service = ERPService(":memory:")
    service.seed(dataset, REF)
    return service


@pytest.fixture(scope="session")
def scenarios(dataset):
    return build_scenarios(dataset)


@pytest.fixture
def by_id(scenarios):
    return {s.scenario_id: s for s in scenarios}
