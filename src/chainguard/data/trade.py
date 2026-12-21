"""UN Comtrade client for real country-to-country trade flows.

The Comtrade public preview endpoint is used when no API key is present; when
``COMTRADE_API_KEY`` is set the keyed subscription endpoint is used. Results are
cached on disk, and a recorded snapshot is bundled as an offline fallback. Every
record produced here is labelled REAL and carries its source URL and fetch time.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import httpx

from .. import config
from ..util import read_json, sha256_text, write_json

COMTRADE_PREVIEW = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
COMTRADE_SUB = "https://comtradeapi.un.org/data/v1/get/C/A/HS"
REPORTER_US = 842
PERIOD = "2023"

ISO3 = {
    "CN": "CHN", "DE": "DEU", "JP": "JPN", "KR": "KOR", "IN": "IND",
    "VN": "VNM", "MX": "MEX", "BR": "BRA", "AE": "ARE", "SG": "SGP",
    "NL": "NLD", "TR": "TUR", "IT": "ITA", "US": "USA",
}
NUMERIC = {
    "CN": 156, "DE": 276, "JP": 392, "KR": 410, "IN": 699, "VN": 704,
    "MX": 484, "BR": 76, "AE": 784, "SG": 702, "NL": 528, "TR": 792,
    "IT": 380, "US": 842,
}
SNAPSHOT_PATH = config.FIXTURE_DIR / "comtrade_snapshot.json"


class ComtradeError(RuntimeError):
    pass


def _cache_path(hs_codes: Iterable[str], partners: Iterable[int]) -> Path:
    key = sha256_text(",".join(hs_codes) + "|" + ",".join(map(str, partners)) + PERIOD)[:16]
    return config.CACHE_DIR / "comtrade" / f"{key}.json"


def _fetch_batch(
    client: httpx.Client,
    hs_codes: list[str],
    partner_codes: list[int],
    api_key: str | None,
) -> list[dict[str, Any]]:
    params = {
        "reporterCode": REPORTER_US,
        "period": PERIOD,
        "partnerCode": ",".join(map(str, partner_codes)),
        "cmdCode": ",".join(hs_codes),
        "flowCode": "M",
    }
    if api_key:
        url = COMTRADE_SUB
        headers = {"Ocp-Apim-Subscription-Key": api_key}
    else:
        url = COMTRADE_PREVIEW
        headers = {}
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            resp = client.get(url, params=params, headers=headers, timeout=config.HTTP_TIMEOUT_S)
            if resp.status_code == 200:
                payload = resp.json()
                return payload.get("data", []) or []
            last_error = ComtradeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
        except (httpx.HTTPError, ValueError) as exc:
            last_error = exc
        time.sleep(1.5 * (attempt + 1))
    raise ComtradeError(f"Comtrade request failed after retries: {last_error}")


def fetch_us_imports(
    hs_codes: list[str],
    partner_countries: list[str],
    refresh: bool = False,
) -> dict[str, Any]:
    """Return USA import flows for the given HS codes and partner countries."""
    hs_codes = sorted(set(hs_codes))
    partners = sorted({NUMERIC[c] for c in partner_countries})
    cache = _cache_path(hs_codes, partners)
    cached = read_json(cache)
    if cached and not refresh:
        return cached

    api_key = os.environ.get("COMTRADE_API_KEY")
    rows: list[dict[str, Any]] = []
    fetched_at = datetime.now(timezone.utc).isoformat()
    source = COMTRADE_SUB if api_key else COMTRADE_PREVIEW
    try:
        with httpx.Client() as client:
            for start in range(0, len(hs_codes), 3):
                batch = hs_codes[start:start + 3]
                raw = _fetch_batch(client, batch, partners, api_key)
                for r in raw:
                    if r.get("flowCode") != "M" or r.get("partnerCode") not in partners:
                        continue
                    value = r.get("primaryValue") or r.get("cifvalue")
                    if value is None:
                        continue
                    country = next((c for c, n in NUMERIC.items() if n == r["partnerCode"]), None)
                    if country is None:
                        continue
                    rows.append({
                        "hs_code": r.get("cmdCode"),
                        "partner_country": country,
                        "partner_iso3": ISO3.get(country),
                        "partner_code": r["partnerCode"],
                        "import_value_usd": float(value),
                        "period": str(r.get("period")),
                        "flow": "US imports (M)",
                    })
                time.sleep(1.0)
    except ComtradeError:
        snapshot = read_json(SNAPSHOT_PATH)
        if snapshot:
            return {**snapshot, "offline_fallback": True}
        raise
    payload = {
        "records": rows,
        "source": source,
        "reporter": "United States (USA, 842)",
        "period": PERIOD,
        "fetched_at": fetched_at,
        "provenance": config.REAL,
        "offline_fallback": False,
    }
    write_json(cache, payload)
    return payload


def save_snapshot(flows: dict[str, Any], path=SNAPSHOT_PATH) -> Any:
    write_json(path, flows)
    return path


def build_trade_links(dataset: dict[str, Any], flows: dict[str, Any]) -> list[dict[str, Any]]:
    """Attach real bilateral import values to supplier→part links."""
    hs_by_part = {p["part_id"]: p["hs_code"] for p in dataset["parts"]}
    sup_by_id = {s["supplier_id"]: s for s in dataset["suppliers"]}
    lookup = {
        (r["hs_code"], r["partner_country"]): r["import_value_usd"]
        for r in flows.get("records", [])
    }
    links = []
    for link in dataset["supplies"]:
        sup = sup_by_id[link["supplier_id"]]
        hs = hs_by_part[link["part_id"]]
        value = lookup.get((hs, sup["country_code"]))
        links.append({
            "supplier_id": sup["supplier_id"],
            "part_id": link["part_id"],
            "hs_code": hs,
            "partner_country": sup["country_code"],
            "bilateral_import_value_usd": value,
            "period": flows.get("period"),
            "source": flows.get("source"),
            "fetched_at": flows.get("fetched_at"),
            "provenance": config.REAL,
        })
    return links


def provenance_entry(flows: dict[str, Any], dataset: dict[str, Any]) -> dict[str, Any]:
    return {
        "dataset": "us_imports_by_hs_and_partner",
        "provenance": config.REAL,
        "source": "UN Comtrade (public preview API; COMTRADE_API_KEY enables the subscription API)",
        "url": flows.get("source"),
        "period": flows.get("period"),
        "fetched_at": flows.get("fetched_at"),
        "records": len(flows.get("records", [])),
        "offline_fallback": flows.get("offline_fallback", False),
        "joined_to": f"{len(dataset['supplies'])} synthetic supplier-part links",
    }
