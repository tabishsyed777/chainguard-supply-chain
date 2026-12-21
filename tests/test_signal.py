import pytest

from chainguard.agents.signal import (SignalAgent, classify_event_type,
                                     credibility_for)


def _ev(i, title, summary="", source="Reuters", url=None):
    return {"event_id": f"EVT-{i}", "title": title, "summary": summary,
            "source": source, "url": url or f"https://example.test/{i}",
            "published_at": "2026-12-21T08:00:00Z", "feed": "test"}


@pytest.mark.parametrize("scenario_id", [f"SCN-{i:02d}" for i in range(1, 21)])
def test_false_alarm_handling(dataset, by_id, scenario_id):
    scenario = by_id[scenario_id]
    signal = SignalAgent(dataset).analyze(scenario.events)
    assert signal.stand_down == scenario.false_alarm, (
        f"{scenario_id}: stand_down={signal.stand_down} expected {scenario.false_alarm}")


def test_classify_priority():
    assert classify_event_type("Typhoon shuts terminal, port closure") == "weather"
    assert classify_event_type("Dockworkers strike as terminal delays grow") == "port_strike"
    assert classify_event_type("Supplier files for bankruptcy after fire") == "supplier_incident"
    assert classify_event_type("Airline strike grounds flights") == "port_strike"


def test_conflicting_reports_cluster_and_reduce(dataset):
    events = [
        _ev(1, "Major strike shuts Shanghai port, all operations halted", "severe", "Reuters"),
        _ev(2, "Minor brief delay at one terminal in Shanghai port", "limited", "blog"),
    ]
    signal = SignalAgent(dataset).analyze(events)
    assert signal.conflicting
    assert len(signal.clusters) == 1
    assert signal.severity < 0.75


def test_resolved_credible_report_stands_down(dataset):
    ev = _ev(1, "Port of Shanghai strike resolved, operations reopened", source="Associated Press")
    signal = SignalAgent(dataset).analyze([ev])
    assert signal.stand_down
    assert signal.clusters[0].resolved


def test_low_credibility_denial_is_not_trusted(dataset):
    ev = _ev(1, "Shanghai strike denied but major terminal delays continue",
             source="anonymous blog", url="https://blog.example/post")
    signal = SignalAgent(dataset).analyze([ev])
    assert credibility_for("anonymous blog", "https://blog.example/post") < 0.5
    assert not signal.stand_down


def test_port_country_augmentation(dataset):
    signal = SignalAgent(dataset).analyze([_ev(1, "Dockworkers strike at Port of Rotterdam")])
    assert "NLRTM" in signal.ports
    assert "NL" in signal.countries


def test_duplicate_url_deduped(dataset):
    a = _ev(1, "Shanghai port strike", url="https://x.test/same")
    b = _ev(2, "Shanghai port strike update", url="https://x.test/same")
    signal = SignalAgent(dataset).analyze([a, b])
    assert len(signal.event_ids) == 1


def test_credibility_ordering():
    assert credibility_for("Reuters", "https://reuters.com") > credibility_for("blog", "https://blog.example")
    assert credibility_for("x", "https://agency.gov") >= 0.9


def test_no_location_stands_down(dataset):
    signal = SignalAgent(dataset).analyze([_ev(1, "Airline strike grounds regional flights")])
    assert signal.stand_down
