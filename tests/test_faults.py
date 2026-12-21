import pytest

from chainguard.faults import FaultInjector, ToolTimeout


def test_tool_timeout_fires_once():
    f = FaultInjector(tool_timeout=True)
    with pytest.raises(ToolTimeout):
        f.maybe_timeout("gdelt_fetch")
    f.maybe_timeout("gdelt_fetch")  # second call is fine
    assert "gdelt_fetch" in f.fired


def test_supplier_stall_after_round_two():
    f = FaultInjector(unresponsive_supplier=True)
    assert not f.supplier_should_stall(1, "SUP-001")
    assert f.supplier_should_stall(2, "SUP-001")
    assert f.supplier_should_stall(3, "SUP-001")
    assert not f.supplier_should_stall(3, "SUP-002")


def test_disabled_faults_do_nothing():
    f = FaultInjector()
    f.maybe_timeout("anything")
    assert not f.supplier_should_stall(5, "SUP-001")
    assert f.as_dict()["fired"] == []
