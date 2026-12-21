from chainguard import config
from chainguard.data import events, trade
from chainguard.data.events import EventFeed, RawEvent, _clean, _parse_gdelt_date, dedupe_events
from chainguard.util import write_json


def test_parse_gdelt_date():
    assert _parse_gdelt_date("20261221T101500Z") == "2026-12-21T10:15:00+00:00"


def test_clean_html():
    assert _clean("<p>Hello &amp; <b>world</b></p>") == "Hello & world"


def test_dedupe_events_by_url():
    a = RawEvent("E1", "Shanghai port strike", "x", "https://x.test/a", "Reuters",
                 "2026-12-21T08:00:00Z", "rss")
    b = RawEvent("E2", "Shanghai port strike update", "y", "https://x.test/a", "AP",
                 "2026-12-21T09:00:00Z", "rss")
    c = RawEvent("E3", "Rotterdam congestion", "z", "https://x.test/b", "gCaptain",
                 "2026-12-21T10:00:00Z", "rss")
    out = dedupe_events([a, b, c])
    assert [e.event_id for e in out] == ["E1", "E3"]


def test_event_feed_snapshot_fallback(monkeypatch, tmp_path):
    def boom(self, *args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(events.GDELTClient, "fetch", boom)
    monkeypatch.setattr(events.RSSClient, "fetch", boom)
    snap = tmp_path / "snap.json"
    ev = RawEvent("E1", "Shanghai port strike", "s", "https://x.test/a", "Reuters",
                  "2026-12-21T08:00:00Z", "rss", provenance="real (recorded snapshot)")
    write_json(snap, {"events": [ev.to_dict()], "source": "rss"})
    monkeypatch.setattr(events, "SNAPSHOT_PATH", snap)
    feed = EventFeed().fetch_live()
    assert feed["source"] == "snapshot"
    assert feed["offline_fallback"] is True
    assert feed["events"][0]["event_id"] == "E1"


def test_build_trade_links():
    dataset = {
        "parts": [{"part_id": "P1", "hs_code": "8542"}],
        "suppliers": [{"supplier_id": "S1", "country_code": "CN"}],
        "supplies": [{"supplier_id": "S1", "part_id": "P1", "rank": 0}],
    }
    flows = {"records": [{"hs_code": "8542", "partner_country": "CN",
                          "import_value_usd": 123.0}],
             "period": "2023", "source": "comtrade", "fetched_at": "now"}
    links = trade.build_trade_links(dataset, flows)
    assert links[0]["bilateral_import_value_usd"] == 123.0
    assert links[0]["provenance"] == "real"
    entry = trade.provenance_entry(flows, dataset)
    assert entry["provenance"] == "real"


def test_trade_offline_fallback(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise trade.ComtradeError("no network")

    monkeypatch.setattr(trade, "_fetch_batch", fail)
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    snap = tmp_path / "comtrade_snapshot.json"
    write_json(snap, {"records": [], "source": "preview", "period": "2023",
                      "fetched_at": "then", "provenance": "real"})
    monkeypatch.setattr(trade, "SNAPSHOT_PATH", snap)
    flows = trade.fetch_us_imports(["8542"], ["CN"])
    assert flows["offline_fallback"] is True
