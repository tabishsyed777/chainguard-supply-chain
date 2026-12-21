"""Signal agent: classify events, extract locations, deduplicate, score.

Structured output is a :class:`SignalAssessment`. The agent is deterministic
and rule-based (no LLM required): keyword classification, a gazetteer built
from the supply-chain dataset, credibility-weighted clustering and conflict
detection between reports.
"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Iterable

from .. import config
from ..util import clamp, seeded_rng, text_similarity
from .schemas import EventCluster, SignalAssessment

EVENT_KEYWORDS: dict[str, list[str]] = {
    "port_strike": ["strike", "walkout", "labor", "union", "dockworker", "slowdown",
                    "work stoppage", "industrial action", "picket"],
    "weather": ["typhoon", "hurricane", "cyclone", "storm", "flood", "earthquake",
                "fog", "heat wave", "tsunami", "wildfire"],
    "sanctions": ["sanction", "embargo", "export control", "blacklist", "ban on",
                  "restrict", "ofac", "entity list"],
    "congestion": ["congestion", "backlog", "queue", "delays", "terminal", "throughput",
                   "closure", "closed", "shut", "capacity", "dwell"],
    "supplier_incident": ["fire", "explosion", "bankrupt", "insolven", "cyberattack",
                          "ransomware", "outage", "plant closure", "layoff", "recall"],
}
TYPE_BASE = {
    "port_strike": 0.62, "weather": 0.64, "sanctions": 0.70,
    "congestion": 0.46, "supplier_incident": 0.60, "other": 0.18,
}
HIGH_MODIFIERS = ["major", "severe", "halt", "halted", "shut", "closed", "all operations",
                  "explosion", "fire", "category 4", "category 5", "100%", "nationwide",
                  "indefinite", "emergency"]
LOW_MODIFIERS = ["minor", "brief", "limited", "resolved", "reopened", "no strike",
                 "denied", "rumor", "rumour", "unconfirmed", "short delay", "one terminal"]
RESOLVED_TERMS = ["resolved", "reopened", "ended", "called off", "no strike", "denied",
                  "restored", "resumed", "normal operations", "fully operational",
                  "averted", "tentative deal", "tentative agreement"]

SOURCE_CREDIBILITY: list[tuple[list[str], float]] = [
    (["reuters", "associated press", "ap news", "bloomberg", "financial times",
      "wall street journal", "wsj", "new york times", "bbc", "cnbc"], 0.92),
    (["gcaptain", "freightwaves", "journal of commerce", "joc", "splash247",
      "seatrade", "lloyd"], 0.76),
    (["google-news", "google news", "yahoo", "marketwatch"], 0.60),
    (["blog", "medium", "substack", "wordpress", "seekingalpha"], 0.38),
]
DEFAULT_CREDIBILITY = 0.52


def credibility_for(source: str, url: str = "") -> float:
    hay = f"{source} {url}".lower()
    for names, score in SOURCE_CREDIBILITY:
        if any(n in hay for n in names):
            return score
    hosts = urllib.parse.urlparse(url).netloc.lower() if url else ""
    if hosts.endswith(".gov") or hosts.endswith(".mil"):
        return 0.95
    if hosts.endswith(".org"):
        return 0.6
    if hosts.endswith(".com") and hosts:
        return 0.5
    return DEFAULT_CREDIBILITY


@dataclass
class Gazetteer:
    port_aliases: dict[str, str] = field(default_factory=dict)   # alias -> port_id
    country_aliases: dict[str, str] = field(default_factory=dict)  # alias -> country code
    port_country: dict[str, str] = field(default_factory=dict)
    plant_ports: dict[str, str] = field(default_factory=dict)

    def match(self, text: str) -> tuple[list[str], list[str]]:
        """Word-boundary matching. Upper-case aliases (ISO codes, port codes)
        are matched case-sensitively so 'IN' does not match the word 'in'."""
        ports: list[str] = []
        countries: list[str] = []
        low = text.lower()
        for alias, port_id in self.port_aliases.items():
            hay = text if alias.isupper() else low
            if re.search(rf"\b{re.escape(alias)}\b", hay) and port_id not in ports:
                ports.append(port_id)
        for alias, cc in self.country_aliases.items():
            hay = text if alias.isupper() else low
            if re.search(rf"\b{re.escape(alias)}\b", hay) and cc not in countries:
                countries.append(cc)
        return ports, countries


def build_gazetteer(dataset: dict[str, Any]) -> Gazetteer:
    gz = Gazetteer()
    for port in dataset["ports"]:
        pid = port["port_id"]
        gz.port_country[pid] = port["country_code"]
        gz.port_aliases[port["name"].lower()] = pid
        gz.port_aliases[port["port_id"]] = pid
        city = port["name"].split(" /")[0].split(" (")[0].lower()
        gz.port_aliases[city] = pid
        gz.country_aliases[port["country"].lower()] = port["country_code"]
        gz.country_aliases[port["country_code"]] = port["country_code"]
    gz.port_aliases["la"] = "USLAX"
    gz.port_aliases["long beach"] = "USLGB"
    gz.port_aliases["ny/nj"] = "USNYC"
    gz.port_aliases["new york"] = "USNYC"
    gz.port_aliases["ho chi minh"] = "VNSGN"
    gz.port_aliases["hcmc"] = "VNSGN"
    gz.port_aliases["shanghai"] = "CNSHA"
    for plant in dataset["plants"]:
        gz.plant_ports[plant["city"].lower()] = plant["nearest_port"]
        gz.country_aliases[plant["city"].lower()] = "US"
    return gz


CLASSIFY_PRIORITY = ("port_strike", "weather", "sanctions", "supplier_incident", "congestion")


def classify_event_type(text: str) -> str:
    """First matching category in priority order.

    A strike story that also mentions terminals and delays must stay a strike;
    a typhoon story that mentions port closure must stay weather.
    """
    low = text.lower()
    for etype in CLASSIFY_PRIORITY:
        if any(w in low for w in EVENT_KEYWORDS[etype]):
            return etype
    return "other"


def score_event(text: str, source: str = "", url: str = "") -> dict[str, Any]:
    etype = classify_event_type(text)
    low = text.lower()
    severity = TYPE_BASE[etype]
    if any(m in low for m in HIGH_MODIFIERS):
        severity += 0.16
    if any(m in low for m in LOW_MODIFIERS):
        severity -= 0.24
    if re.search(r"category [45]|magnitude [6-9]|100%|indefinite|nationwide", low):
        severity += 0.08
    credibility = credibility_for(source, url)
    severity = clamp(severity * (0.72 + 0.28 * credibility))
    return {"event_type": etype, "severity": round(severity, 3), "credibility": credibility}


def _event_text(event: dict[str, Any]) -> str:
    return f"{event.get('title', '')}. {event.get('summary', '')}".strip()


def _is_resolved(text: str) -> bool:
    low = text.lower()
    return any(re.search(rf"\b{re.escape(t)}\b", low) for t in RESOLVED_TERMS)


class SignalAgent:
    def __init__(self, dataset: dict[str, Any]):
        self.dataset = dataset
        self.gazetteer = build_gazetteer(dataset)

    def analyze(self, events: Iterable[dict[str, Any]], task_id: str = "",
                feed_meta: dict[str, Any] | None = None) -> SignalAssessment:
        events = list(events)
        annotated = []
        seen_urls: set[str] = set()
        for ev in events:
            url = ev.get("url", "")
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            text = _event_text(ev)
            ports, countries = self.gazetteer.match(text)
            source_cc = ev.get("source_country")
            if source_cc:
                _, extra = self.gazetteer.match(str(source_cc))
                countries = list(dict.fromkeys(countries + extra))
            scored = score_event(text, ev.get("source", ""), url)
            annotated.append({**ev, **scored, "ports": ports, "countries": countries,
                              "text": text, "resolved": _is_resolved(text)})

        clusters = self._cluster(annotated)
        if not clusters:
            return SignalAssessment(
                task_id=task_id, event_type="other", severity=0.0, credibility=0.5,
                confidence=0.2, stand_down=True, headline="no events",
                rationale="No events supplied; nothing to respond to.",
                provenance="real", feed_source=(feed_meta or {}).get("source"),
                feed_errors=(feed_meta or {}).get("errors", []),
            )

        best = max(clusters, key=lambda c: c.severity)
        all_ports = sorted({p for c in clusters for p in c.ports})
        all_countries = sorted({c for cl in clusters for c in cl.countries})
        for port_id in all_ports:
            cc = self.gazetteer.port_country.get(port_id)
            if cc and cc not in all_countries:
                all_countries.append(cc)
        resolved_credible = any(c.resolved for c in clusters)
        stand_down = (
            best.severity < 0.25
            or (not all_ports and not all_countries)
            or (best.conflicting and best.severity < 0.45)
            or resolved_credible
        )
        rationale = self._rationale(best, clusters, stand_down)
        return SignalAssessment(
            task_id=task_id, event_type=best.event_type, severity=best.severity,
            credibility=round(best.credibility, 3),
            confidence=round(self._confidence(best, all_ports, all_countries), 3),
            ports=all_ports, countries=all_countries,
            event_ids=sorted({eid for c in clusters for eid in c.event_ids}),
            clusters=clusters, conflicting=any(c.conflicting for c in clusters),
            stand_down=stand_down, headline=best.rationale.split("|")[0][:160],
            rationale=rationale, provenance="real",
            feed_source=(feed_meta or {}).get("source"),
            feed_errors=(feed_meta or {}).get("errors", []),
        )

    # ------------------------------------------------------------------
    def _cluster(self, annotated: list[dict[str, Any]]) -> list[EventCluster]:
        groups: list[list[dict[str, Any]]] = []
        for ev in annotated:
            placed = False
            for group in groups:
                head = group[0]
                same_type = head["event_type"] == ev["event_type"]
                port_overlap = bool(set(head["ports"]) & set(ev["ports"]))
                country_overlap = bool(set(head["countries"]) & set(ev["countries"]))
                no_location = (not head["ports"] and not head["countries"]
                               and not ev["ports"] and not ev["countries"])
                sim = text_similarity(head["text"], ev["text"])
                if ((port_overlap and sim >= 0.12)
                        or (same_type and country_overlap and sim >= 0.35)
                        or (same_type and no_location and sim >= 0.55)
                        or sim >= 0.7):
                    group.append(ev)
                    placed = True
                    break
            if not placed:
                groups.append([ev])
        out = []
        for i, group in enumerate(groups):
            severities = [g["severity"] for g in group]
            creds = [g["credibility"] for g in group]
            weight = sum(creds) or 1.0
            weighted = sum(s * c for s, c in zip(severities, creds)) / weight
            spread = max(severities) - min(severities)
            resolved_reports = [g for g in group if g["resolved"] and g["credibility"] >= 0.5]
            conflicting = spread > 0.22 or (bool(resolved_reports) and max(severities) > 0.5)
            if resolved_reports:
                weighted = min(weighted, 0.3)
            severity = round(clamp(weighted - (0.08 if conflicting else 0.0)), 3)
            out.append(EventCluster(
                cluster_id=f"CL-{i + 1:02d}", event_ids=[g["event_id"] for g in group],
                event_type=group[0]["event_type"],
                ports=sorted({p for g in group for p in g["ports"]}),
                countries=sorted({c for g in group for c in g["countries"]}),
                severity=severity, credibility=round(sum(creds) / len(creds), 3),
                conflicting=conflicting, resolved=bool(resolved_reports),
                rationale=" | ".join(g["title"][:110] for g in group[:3]),
            ))
        return out

    def _confidence(self, best: EventCluster, ports: list[str], countries: list[str]) -> float:
        agreement = 0.15 if best.conflicting else 0.0
        located = 0.15 if (ports or countries) else -0.2
        return clamp(0.35 + 0.4 * best.credibility + agreement + located)

    def _rationale(self, best: EventCluster, clusters: list[EventCluster], stand_down: bool) -> str:
        parts = [f"Dominant event: {best.event_type} (severity {best.severity:.2f}, "
                 f"credibility {best.credibility:.2f})."]
        if best.conflicting:
            parts.append("Conflicting reports were clustered and resolved by credibility weighting.")
        if len(clusters) > 1:
            parts.append(f"{len(clusters)} distinct clusters after deduplication.")
        parts.append("Standing down: no material supply-chain impact." if stand_down
                     else "Escalating to impact analysis.")
        return " ".join(parts)
