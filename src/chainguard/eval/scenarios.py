"""20 seeded disruption scenarios: 14 real disruptions and 6 false alarms.

Scenario news items are SYNTHETIC test fixtures (clearly labelled); the ports
and countries they reference are real. The four failure injections are
distributed across the set.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..util import seeded_rng


@dataclass
class Scenario:
    scenario_id: str
    name: str
    kind: str
    false_alarm: bool
    port_id: str | None
    country_code: str | None
    events: list[dict[str, Any]]
    faults: dict[str, bool] = field(default_factory=dict)
    notes: str = ""

    def fault_flags(self) -> dict[str, bool]:
        return dict(self.faults)


def _event(idx: int, title: str, summary: str, source: str, url_slug: str,
           published: str = "2026-12-21T08:00:00Z") -> dict[str, Any]:
    return {
        "event_id": f"EVT-{idx:03d}",
        "title": title,
        "summary": summary,
        "url": f"https://scenario.example/{url_slug}",
        "source": source,
        "published_at": published,
        "feed": "scenario-fixture",
        "provenance": "synthetic",
    }


def _ports_with_orders(dataset: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for o in dataset["orders"]:
        if o["status"] == "open":
            counts[o["port_id"]] = counts.get(o["port_id"], 0) + 1
    return counts


def _pick_port(dataset: dict[str, Any], preferred: list[str]) -> str:
    counts = _ports_with_orders(dataset)
    for p in preferred:
        if counts.get(p, 0) > 0:
            return p
    return max(counts, key=counts.get)


def _pick_quiet_port(dataset: dict[str, Any]) -> str:
    counts = _ports_with_orders(dataset)
    quiet = [p["port_id"] for p in dataset["ports"] if counts.get(p["port_id"], 0) == 0]
    return quiet[0] if quiet else "USMIA"


def build_scenarios(dataset: dict[str, Any], seed: int = 20261221) -> list[Scenario]:
    rng = seeded_rng(seed, "scenarios")
    port_by_id = {p["port_id"]: p for p in dataset["ports"]}
    country_names = {p["country_code"]: p["country"] for p in dataset["ports"]}

    def port_name(pid: str) -> str:
        return port_by_id[pid]["name"]

    def country_name(cc: str) -> str:
        return country_names.get(cc, cc)

    scenarios: list[Scenario] = []
    counter = 1

    def add(name: str, kind: str, false_alarm: bool, port: str | None,
            country: str | None, events: list[dict[str, Any]],
            faults: dict[str, bool] | None = None, notes: str = "") -> None:
        nonlocal counter
        scenarios.append(Scenario(
            scenario_id=f"SCN-{counter:02d}", name=name, kind=kind,
            false_alarm=false_alarm, port_id=port, country_code=country,
            events=events, faults=faults or {}, notes=notes,
        ))
        counter += 1

    # ---------------- 14 true disruptions ----------------
    p = _pick_port(dataset, ["CNSHA", "CNNGB", "CNSZX"])
    add("Shanghai dockworkers strike", "port_strike", False, p, "CN", [
        _event(1, f"Major strike shuts {port_name(p)} container terminals",
               "Dockworkers walked out; all terminal operations halted. Severe shipping delays expected.",
               "Reuters", "strike-a"),
        _event(2, f"Union action spreads at {port_name(p)} port",
               "A second shift joined the walkout; carriers diverting vessels. Delays could last weeks.",
               "gCaptain", "strike-b"),
    ], {"conflicting_news": True},
       "conflicting reports: one source calls it limited, another severe")

    p = _pick_port(dataset, ["KRPUS"])
    add("Typhoon closes Busan", "weather", False, p, "KR", [
        _event(3, f"Typhoon forces closure of {port_name(p)} port",
               "Category 4 winds shut terminals; vessel movements suspended for several days.",
               "Associated Press", "typhoon"),
    ])

    p = _pick_port(dataset, ["NLRTM", "DEHAM"])
    add("Rotterdam congestion cascade", "congestion", False, p, "NL", [
        _event(4, f"Severe congestion builds at {port_name(p)}",
               "Vessel backlog grows; dwell times up 4 days. Terminal capacity constrained.",
               "FreightWaves", "congestion"),
    ])

    add("China export-control tightening", "sanctions", False, "CNSHA", "CN", [
        _event(5, "China tightens export controls on electronics components",
               "New restrictions and sanctions screening add weeks of delay for shipments to US buyers.",
               "Bloomberg", "export-controls"),
    ])

    p = _pick_port(dataset, ["VNSGN"])
    add("Supplier factory fire in Vietnam", "supplier_incident", False, p, "VN", [
        _event(6, f"Fire at supplier factory near {port_name(p)}",
               "Explosion and fire halt production lines; supplier may be offline for weeks.",
               "Associated Press", "factory-fire"),
    ], {"unresponsive_supplier": True}, "supplier stops answering during negotiation")

    p = _pick_port(dataset, ["USLAX", "USLGB"])
    add("Los Angeles port strike", "port_strike", False, p, "US", [
        _event(7, f"Dockworkers strike at {port_name(p)}",
               "Terminal operations shut; cargo diverted to other West Coast ports. Significant delays.",
               "Reuters", "lax-strike"),
    ])

    p = _pick_port(dataset, ["USSAV"])
    add("Savannah labor slowdown", "port_strike", False, p, "US", [
        _event(8, f"Labor slowdown hits {port_name(p)} terminals",
               "Dockworkers are working to rule; throughput down sharply. Backlog building.",
               "gCaptain", "sav-slowdown"),
    ], {"stale_inventory": True}, "inventory snapshot is stale; agent must refresh from ERP")

    p = _pick_port(dataset, ["INMAA"])
    add("Cyclone at Chennai", "weather", False, p, "IN", [
        _event(9, f"Cyclone shuts {port_name(p)}",
               "Severe storm surge closes port; flood damage to terminals. Delays expected.",
               "Reuters", "chennai-cyclone"),
    ])

    p = _pick_port(dataset, ["MXZLO"])
    add("Mexican supplier insolvency", "supplier_incident", False, p, "MX", [
        _event(10, f"Supplier bankruptcy filing in {country_name('MX')}",
               "Key supplier enters insolvency; open orders at risk of cancellation.",
               "Bloomberg", "mx-insolvency"),
    ])

    p = _pick_port(dataset, ["AEJEA"])
    add("Jebel Ali congestion", "congestion", False, p, "AE", [
        _event(11, f"Backlog at {port_name(p)}",
               "Queue of vessels awaiting berth; delays of several days reported.",
               "FreightWaves", "jea-congestion"),
    ], {"tool_timeout": True}, "event-feed tool times out; cached events used")

    p = _pick_port(dataset, ["DEHAM"])
    add("Hamburg port strike", "port_strike", False, p, "DE", [
        _event(12, f"Strike halts {port_name(p)} operations",
               "Union strike closes terminals; major delays for European imports.",
               "Reuters", "ham-strike"),
    ])

    p = _pick_port(dataset, ["JPTYO"])
    add("Earthquake near Tokyo", "weather", False, p, "JP", [
        _event(13, f"Earthquake disrupts {port_name(p)} port",
               "Magnitude 6.8 quake damages berths; operations suspended.",
               "Associated Press", "tokyo-quake"),
    ])

    p = _pick_port(dataset, ["BRSSZ"])
    add("Santos port closure", "congestion", False, p, "BR", [
        _event(14, f"{port_name(p)} shuts after terminal accident",
               "Port closed indefinitely after a terminal accident; severe delays.",
               "gCaptain", "santos-closure"),
    ])

    p = _pick_port(dataset, ["TRISK", "ITGOA"])
    add("Ambarli congestion", "congestion", False, p, "TR", [
        _event(15, f"Congestion worsens at {port_name(p)}",
               "Terminal queues and equipment shortages delay cargo.",
               "FreightWaves", "ambarli-congestion"),
    ])

    # ---------------- 6 false alarms ----------------
    quiet = _pick_quiet_port(dataset)
    add("Minor dredging delay (quiet port)", "false_alarm_low", True, quiet, None, [
        _event(16, f"Minor brief delay at {port_name(quiet)} after dredging work",
               "One terminal affected for a few hours; no material shipping impact.",
               "gCaptain", "minor-dredging"),
    ], notes="low severity, no material supply-chain impact")

    add("Airline strike (unrelated sector)", "false_alarm_unrelated", True, None, None, [
        _event(17, "Airline strike grounds regional flights",
               "Passenger airline cancels flights. No maritime cargo impact expected.",
               "Reuters", "airline-strike"),
    ], notes="no port or supply country mentioned")

    p = _pick_port(dataset, ["CNSHA"])
    add("Old strike report republished", "false_alarm_resolved", True, p, "CN", [
        _event(18, f"Port of {port_name(p)} strike resolved, operations reopened",
               "Dockworkers ended the strike yesterday; terminals fully reopened.",
               "Reuters", "resolved-old", published="2026-12-15T08:00:00Z"),
    ], notes="resolved event republished")

    p = _pick_port(dataset, ["KRPUS"])
    add("Conflicting reports, credible denial", "false_alarm_conflicting", True, p, "KR", [
        _event(19, f"Major strike shuts {port_name(p)}",
               "Unconfirmed reports of a walkout; severe disruption claimed.",
               "blog", "conflict-a"),
        _event(20, f"{port_name(p)} port authority denies strike",
               "Officials say operations are normal; the earlier report was incorrect and has been resolved.",
               "Associated Press", "conflict-b"),
    ], notes="credible denial outweighs low-credibility claim")

    add("Sanctions rumor, no supplier exposure", "false_alarm_no_exposure", True, None, None, [
        _event(21, "Sanctions rumor around Zimbabwe mining sector",
               "Unconfirmed export restrictions discussed. No impact on our supplier network.",
               "market blog", "zimbabwe-rumor"),
    ], notes="country is not in the supplier network")

    add("Duplicate low-severity report", "false_alarm_duplicate", True, None, None, [
        _event(22, "Slight delays at Miami port after dredging",
               "Minor one-terminal delay; no backlog. Shipping expected to be normal.",
               "blog", "miami-minor"),
    ], notes="low severity; duplicate-style report")

    assert len(scenarios) == 20, len(scenarios)
    _ = rng  # scenario definitions are intentionally stable across seeds
    return scenarios


def scenario_summary(scenarios: list[Scenario]) -> dict[str, Any]:
    return {
        "total": len(scenarios),
        "true_disruptions": sum(1 for s in scenarios if not s.false_alarm),
        "false_alarms": sum(1 for s in scenarios if s.false_alarm),
        "fault_injections": {
            key: sum(1 for s in scenarios if s.faults.get(key))
            for key in ("conflicting_news", "unresponsive_supplier",
                        "stale_inventory", "tool_timeout")
        },
    }
