"""Live event feed: GDELT DOC 2.0 with an RSS fallback.

GDELT rate-limits aggressively (one request / 5 s). The client therefore
throttles, retries once, and falls back to news RSS; a recorded snapshot keeps
the system usable when the network is unavailable. Live records are REAL data.
"""

from __future__ import annotations

import html
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any

import httpx

from .. import config
from ..util import read_json, text_similarity, write_json

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
_GOOGLE_QUERY = (
    "port (strike OR congestion OR closure OR typhoon OR sanctions) "
    "(Shanghai OR Ningbo OR Shenzhen OR Busan OR Rotterdam OR Hamburg OR "
    "\"Los Angeles\" OR Savannah OR Houston OR Chennai OR \"Ho Chi Minh\" OR "
    "Manzanillo OR Santos OR \"Jebel Ali\" OR Singapore OR Tokyo OR Istanbul OR Genoa)"
)
RSS_FEEDS = [
    ("gcaptain", "https://gcaptain.com/feed/"),
    ("google-news", "https://news.google.com/rss/search?q="
                    + urllib.parse.quote(_GOOGLE_QUERY) + "&hl=en-US&gl=US&ceid=US:en"),
]
SNAPSHOT_PATH = config.FIXTURE_DIR / "event_snapshot.json"

_last_gdelt_call = 0.0


@dataclass
class RawEvent:
    event_id: str
    title: str
    summary: str
    url: str
    source: str
    published_at: str
    feed: str
    source_country: str | None = None
    language: str = "English"
    provenance: str = config.REAL
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "RawEvent":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in payload.items() if k in known})


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _event_id(url: str, title: str) -> str:
    import hashlib

    return "EVT-" + hashlib.sha1(f"{url}|{title}".encode()).hexdigest()[:12]


class GDELTClient:
    def __init__(self, min_interval: float = config.GDELT_MIN_INTERVAL_S):
        self.min_interval = min_interval

    def _throttle(self) -> None:
        global _last_gdelt_call
        wait = self.min_interval - (time.monotonic() - _last_gdelt_call)
        if wait > 0:
            time.sleep(wait)
        _last_gdelt_call = time.monotonic()

    def fetch(self, query: str, max_records: int = 50, timespan: str = "3d") -> list[RawEvent]:
        params = {
            "query": query,
            "mode": "artlist",
            "maxrecords": str(max_records),
            "format": "json",
            "timespan": timespan,
            "sort": "hybridrel",
        }
        with httpx.Client() as client:
            for attempt in range(2):
                self._throttle()
                resp = client.get(GDELT_URL, params=params, timeout=config.HTTP_TIMEOUT_S)
                if resp.status_code == 429:
                    if attempt == 0:
                        time.sleep(self.min_interval + 2)
                        continue
                    raise RuntimeError("GDELT rate limit (429)")
                resp.raise_for_status()
                if not resp.text.strip():
                    return []
                try:
                    payload = resp.json()
                except ValueError:
                    raise RuntimeError("GDELT returned non-JSON (likely rate limit text)")
                out = []
                for article in payload.get("articles", []):
                    title = _clean(article.get("title", ""))
                    url = article.get("url", "")
                    published = _parse_gdelt_date(article.get("seendate", ""))
                    out.append(RawEvent(
                        event_id=_event_id(url, title), title=title,
                        summary=_clean(article.get("title", "")), url=url,
                        source=article.get("domain", "gdelt"), published_at=published,
                        feed="gdelt", source_country=article.get("sourcecountry"),
                        language=article.get("language", "English"),
                    ))
                return out
        return []


def _parse_gdelt_date(raw: str) -> str:
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%d%H%M%S"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc).isoformat()
        except (ValueError, TypeError):
            continue
    return datetime.now(timezone.utc).isoformat()


class RSSClient:
    def __init__(self, feeds: list[tuple[str, str]] | None = None):
        self.feeds = feeds or RSS_FEEDS

    def fetch(self, limit: int = 50) -> list[RawEvent]:
        out: list[RawEvent] = []
        with httpx.Client() as client:
            for name, url in self.feeds:
                try:
                    resp = client.get(url, timeout=config.HTTP_TIMEOUT_S,
                                      headers={"User-Agent": "ChainGuard/0.1 (+research)"})
                    resp.raise_for_status()
                    root = ET.fromstring(resp.content)
                except (httpx.HTTPError, ET.ParseError):
                    continue
                for item in root.iter("item"):
                    title = _clean(item.findtext("title", ""))
                    link = item.findtext("link", "") or ""
                    desc = _clean(item.findtext("description", ""))
                    pub = item.findtext("pubDate", "") or ""
                    source = item.findtext("source", "") or name
                    out.append(RawEvent(
                        event_id=_event_id(link, title), title=title, summary=desc,
                        url=link, source=_clean(source), published_at=_parse_rss_date(pub),
                        feed=f"rss:{name}", language="English",
                    ))
                    if len(out) >= limit:
                        return out
        return out


def _parse_rss_date(raw: str) -> str:
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z"):
        try:
            return datetime.strptime(raw.strip(), fmt).astimezone(timezone.utc).isoformat()
        except (ValueError, AttributeError):
            continue
    return datetime.now(timezone.utc).isoformat()


def dedupe_events(events: list[RawEvent], threshold: float = 0.82) -> list[RawEvent]:
    kept: list[RawEvent] = []
    seen_urls: set[str] = set()
    for ev in events:
        if ev.url and ev.url in seen_urls:
            continue
        if any(text_similarity(ev.title, k.title) >= threshold for k in kept):
            continue
        kept.append(ev)
        if ev.url:
            seen_urls.add(ev.url)
    return kept


class EventFeed:
    """Fetches live events with GDELT → RSS → snapshot fallback."""

    def __init__(self, gdelt: GDELTClient | None = None, rss: RSSClient | None = None):
        self.gdelt = gdelt or GDELTClient()
        self.rss = rss or RSSClient()

    def fetch_live(
        self,
        query: str = ("(port strike OR port congestion OR port closure OR typhoon OR sanctions) "
                      "(Shanghai OR Ningbo OR Shenzhen OR Busan OR Rotterdam OR Hamburg OR "
                      "\"Los Angeles\" OR Savannah OR Houston OR Chennai OR Vietnam OR Manzanillo "
                      "OR Santos OR \"Jebel Ali\" OR Singapore OR Tokyo OR Istanbul OR Genoa "
                      "OR China OR Germany)"),
        limit: int = 50,
        fault_injector: Any = None,
        save_snapshot: bool = False,
    ) -> dict[str, Any]:
        errors: list[str] = []
        events: list[RawEvent] = []
        used = "gdelt"
        if fault_injector is not None:
            fault_injector.maybe_timeout("gdelt_fetch")
        try:
            events = self.gdelt.fetch(query, max_records=limit)
        except Exception as exc:  # rate limits, network, injected timeouts
            errors.append(f"gdelt: {exc}")
        if not events:
            used = "rss"
            try:
                events = self.rss.fetch(limit=limit)
            except Exception as exc:
                errors.append(f"rss: {exc}")
        if not events:
            used = "snapshot"
            snap = read_json(SNAPSHOT_PATH, {}) or {}
            events = [RawEvent.from_dict(e) for e in snap.get("events", [])]
            if not events:
                raise RuntimeError(f"no live events and no snapshot available: {errors}")
        events = dedupe_events(events)
        payload = {
            "events": [e.to_dict() for e in events],
            "source": used,
            "query": query,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "errors": errors,
            "offline_fallback": used == "snapshot",
            "provenance": config.REAL if used != "snapshot" else "real (recorded snapshot)",
        }
        if save_snapshot and used != "snapshot":
            write_json(SNAPSHOT_PATH, payload)
        return payload


def event_to_text(event: dict[str, Any] | RawEvent) -> str:
    e = event.to_dict() if isinstance(event, RawEvent) else event
    return f"{e.get('title', '')}. {e.get('summary', '')}".strip()


def search_url(query: str) -> str:
    return "https://www.google.com/search?q=" + urllib.parse.quote(query)
