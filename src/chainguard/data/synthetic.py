"""Seeded synthetic supply-chain layer.

Everything produced here is SYNTHETIC. Real-world *references* are used for
countries and ports (so the map is meaningful), and every company, part, plant,
order and inventory figure is generated. Real trade values are attached later
by ``chainguard.data.trade`` from UN Comtrade.

The generator is deterministic: ``generate_supply_chain(seed)`` returns the
same structure for the same seed and reference date.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from .. import config
from ..util import seeded_rng, write_json

# ---------------------------------------------------------------------------
# Real geographic references (ports use UN/LOCODE identifiers and real coords)
# ---------------------------------------------------------------------------
PORTS: list[dict[str, Any]] = [
    {"port_id": "CNSHA", "name": "Shanghai", "country_code": "CN", "country": "China", "lat": 31.23, "lon": 121.47, "turnaround_days": 3.5},
    {"port_id": "CNNGB", "name": "Ningbo-Zhoushan", "country_code": "CN", "country": "China", "lat": 29.87, "lon": 121.55, "turnaround_days": 3.2},
    {"port_id": "CNSZX", "name": "Shenzhen", "country_code": "CN", "country": "China", "lat": 22.54, "lon": 114.06, "turnaround_days": 2.8},
    {"port_id": "SGSIN", "name": "Singapore", "country_code": "SG", "country": "Singapore", "lat": 1.26, "lon": 103.84, "turnaround_days": 2.1},
    {"port_id": "NLRTM", "name": "Rotterdam", "country_code": "NL", "country": "Netherlands", "lat": 51.95, "lon": 4.14, "turnaround_days": 2.4},
    {"port_id": "DEHAM", "name": "Hamburg", "country_code": "DE", "country": "Germany", "lat": 53.55, "lon": 9.99, "turnaround_days": 2.6},
    {"port_id": "USLAX", "name": "Los Angeles", "country_code": "US", "country": "United States", "lat": 33.74, "lon": -118.27, "turnaround_days": 2.2},
    {"port_id": "USLGB", "name": "Long Beach", "country_code": "US", "country": "United States", "lat": 33.75, "lon": -118.19, "turnaround_days": 2.4},
    {"port_id": "USSAV", "name": "Savannah", "country_code": "US", "country": "United States", "lat": 32.08, "lon": -81.09, "turnaround_days": 1.9},
    {"port_id": "USHOU", "name": "Houston", "country_code": "US", "country": "United States", "lat": 29.76, "lon": -95.37, "turnaround_days": 2.0},
    {"port_id": "KRPUS", "name": "Busan", "country_code": "KR", "country": "South Korea", "lat": 35.10, "lon": 129.04, "turnaround_days": 2.7},
    {"port_id": "VNSGN", "name": "Ho Chi Minh City", "country_code": "VN", "country": "Vietnam", "lat": 10.82, "lon": 106.63, "turnaround_days": 3.0},
    {"port_id": "INMAA", "name": "Chennai", "country_code": "IN", "country": "India", "lat": 13.08, "lon": 80.27, "turnaround_days": 3.8},
    {"port_id": "MXZLO", "name": "Manzanillo", "country_code": "MX", "country": "Mexico", "lat": 19.05, "lon": -104.31, "turnaround_days": 3.1},
    {"port_id": "BRSSZ", "name": "Santos", "country_code": "BR", "country": "Brazil", "lat": -23.96, "lon": -46.33, "turnaround_days": 4.2},
    {"port_id": "AEJEA", "name": "Jebel Ali", "country_code": "AE", "country": "United Arab Emirates", "lat": 25.01, "lon": 55.06, "turnaround_days": 2.3},
    {"port_id": "JPTYO", "name": "Tokyo", "country_code": "JP", "country": "Japan", "lat": 35.65, "lon": 139.84, "turnaround_days": 2.0},
    {"port_id": "TRISK", "name": "Ambarli (Istanbul)", "country_code": "TR", "country": "Turkey", "lat": 40.97, "lon": 28.68, "turnaround_days": 2.9},
    {"port_id": "ITGOA", "name": "Genoa", "country_code": "IT", "country": "Italy", "lat": 44.41, "lon": 8.93, "turnaround_days": 2.8},
    {"port_id": "USNYC", "name": "New York / New Jersey", "country_code": "US", "country": "United States", "lat": 40.68, "lon": -74.04, "turnaround_days": 2.1},
    {"port_id": "USCHS", "name": "Charleston", "country_code": "US", "country": "United States", "lat": 32.78, "lon": -79.93, "turnaround_days": 1.8},
    {"port_id": "USSEA", "name": "Seattle", "country_code": "US", "country": "United States", "lat": 47.60, "lon": -122.33, "turnaround_days": 2.0},
    {"port_id": "USOAK", "name": "Oakland", "country_code": "US", "country": "United States", "lat": 37.80, "lon": -122.27, "turnaround_days": 2.2},
    {"port_id": "USMIA", "name": "Miami", "country_code": "US", "country": "United States", "lat": 25.77, "lon": -80.19, "turnaround_days": 1.7},
    {"port_id": "USORF", "name": "Norfolk", "country_code": "US", "country": "United States", "lat": 36.85, "lon": -76.30, "turnaround_days": 1.8},
]

# Supplier country mix (20 suppliers). Ports are real; companies are fictional.
SUPPLIER_COUNTRIES = [
    "CN", "CN", "CN", "DE", "DE", "JP", "JP", "KR", "IN", "IN",
    "VN", "VN", "MX", "MX", "BR", "AE", "SG", "NL", "TR", "IT",
]
COUNTRY_PORTS = {
    "CN": ["CNSHA", "CNNGB", "CNSZX"],
    "DE": ["DEHAM"], "JP": ["JPTYO"], "KR": ["KRPUS"], "IN": ["INMAA"],
    "VN": ["VNSGN"], "MX": ["MXZLO"], "BR": ["BRSSZ"], "AE": ["AEJEA"],
    "SG": ["SGSIN"], "NL": ["NLRTM"], "TR": ["TRISK"], "IT": ["ITGOA"],
    "US": ["USLAX"],
}
COUNTRY_LEAD = {
    "CN": (26, 40), "DE": (18, 27), "JP": (22, 31), "KR": (24, 32),
    "IN": (27, 38), "VN": (28, 40), "MX": (9, 16), "BR": (18, 27),
    "AE": (22, 31), "SG": (20, 29), "NL": (17, 25), "TR": (21, 30),
    "IT": (19, 28), "US": (3, 8),
}

_NAME_A = ["Meridian", "Kestrel", "Northwind", "Aurora", "Vantage", "Cobalt",
           "Summit", "Orchid", "Tidewater", "Ironwood", "Lumen", "Pinnacle",
           "Cedar", "Zenith", "Harbor", "Quartz", "Falcon", "Terra", "Nimbus", "Solstice"]
_NAME_B = ["Components", "Industries", "Manufacturing", "Precision", "Works",
           "Systems", "Fabrication", "Microtech"]

PARTS = [
    ("Servo Motor", "8541", "electronics", 420.0, 2.4),
    ("Hydraulic Valve", "8481", "machinery", 185.0, 1.2),
    ("Lithium Cell", "8507", "electronics", 96.0, 0.8),
    ("Printed Circuit Board", "8534", "electronics", 64.0, 0.4),
    ("Microcontroller", "8542", "electronics", 38.0, 0.1),
    ("Bearing Assembly", "8483", "machinery", 72.0, 0.9),
    ("Optical Sensor", "9001", "optics", 210.0, 0.3),
    ("Titanium Fastener", "7326", "metal", 14.0, 0.2),
    ("Polymer Housing", "3926", "plastics", 22.0, 0.6),
    ("Wiring Harness", "8544", "electronics", 58.0, 1.1),
    ("Display Panel", "8524", "electronics", 132.0, 0.7),
    ("Pump Seal", "4016", "rubber", 18.0, 0.15),
    ("Gearbox", "8483", "machinery", 540.0, 8.5),
    ("Battery Module", "8507", "electronics", 780.0, 6.0),
    ("Connector Set", "8536", "electronics", 26.0, 0.25),
    ("Thermal Pad", "3920", "plastics", 9.0, 0.05),
    ("Linear Actuator", "8412", "machinery", 310.0, 3.2),
    ("Rotary Encoder", "8543", "electronics", 88.0, 0.35),
    ("Aluminum Frame", "7606", "metal", 120.0, 4.4),
    ("Drive Shaft", "8483", "machinery", 260.0, 7.2),
    ("Power Relay", "8536", "electronics", 31.0, 0.2),
    ("Filter Cartridge", "8421", "machinery", 16.0, 0.3),
    ("Cable Assembly", "8544", "electronics", 44.0, 0.9),
    ("Touch Controller", "8542", "electronics", 112.0, 0.4),
]

PLANTS = [
    {"plant_id": "PLT-AUS", "name": "Austin Drivetrain", "city": "Austin", "state": "TX", "lat": 30.27, "lon": -97.74, "product": "EV drivetrain", "daily_revenue": 520_000, "units_per_day": 96, "nearest_port": "USHOU"},
    {"plant_id": "PLT-CMH", "name": "Columbus Robotics", "city": "Columbus", "state": "OH", "lat": 39.96, "lon": -83.00, "product": "Industrial robots", "daily_revenue": 310_000, "units_per_day": 54, "nearest_port": "USNYC"},
    {"plant_id": "PLT-MEM", "name": "Memphis Medical", "city": "Memphis", "state": "TN", "lat": 35.15, "lon": -90.05, "product": "Medical devices", "daily_revenue": 240_000, "units_per_day": 120, "nearest_port": "USSAV"},
    {"plant_id": "PLT-RNO", "name": "Reno Energy Storage", "city": "Reno", "state": "NV", "lat": 39.53, "lon": -119.81, "product": "Grid battery modules", "daily_revenue": 410_000, "units_per_day": 72, "nearest_port": "USOAK"},
    {"plant_id": "PLT-CLT", "name": "Charlotte Actuators", "city": "Charlotte", "state": "NC", "lat": 35.23, "lon": -80.84, "product": "Aerospace actuators", "daily_revenue": 380_000, "units_per_day": 48, "nearest_port": "USCHS"},
]


def _business_days_offset(base: date, days: int) -> date:
    """Add calendar days, nudging weekends forward to Monday."""
    d = base + timedelta(days=days)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def generate_supply_chain(seed: int = 7, reference_date: date | None = None) -> dict[str, Any]:
    ref = reference_date or config.today()
    rng = seeded_rng(seed, "supply-chain-v1")
    port_by_id = {p["port_id"]: p for p in PORTS}

    ports = []
    for p in PORTS:
        q = dict(p)
        q["congestion_index"] = round(rng.uniform(0.08, 0.62), 3)
        q["provenance"] = config.REAL
        ports.append(q)

    # ---- suppliers -------------------------------------------------------
    suppliers = []
    for i, cc in enumerate(SUPPLIER_COUNTRIES):
        port_id = COUNTRY_PORTS[cc][i % len(COUNTRY_PORTS[cc])]
        lo, hi = COUNTRY_LEAD[cc]
        suppliers.append({
            "supplier_id": f"SUP-{i + 1:03d}",
            "name": f"{_NAME_A[i]} {_NAME_B[i % len(_NAME_B)]}",
            "country_code": cc,
            "country": port_by_id[port_id]["country"],
            "city": port_by_id[port_id]["name"],
            "port_id": port_id,
            "tier": 1 if i % 3 else 2,
            "lead_time_days": int(rng.randint(lo, hi)),
            "reliability": round(rng.uniform(0.72, 0.99), 3),
            "capacity_units": int(rng.randint(2_000, 18_000)),
            "price_index": round(rng.uniform(0.88, 1.22), 3),
            "approved_vendor": bool(rng.random() > 0.12),
            "contact_email": f"orders@{_NAME_A[i].lower()}-{_NAME_B[i % len(_NAME_B)].lower()}.example",
            "provenance": config.SYNTHETIC,
        })

    # ---- parts + supplier-part links -------------------------------------
    parts = []
    supplies: list[dict[str, Any]] = []
    for i, (name, hs, category, cost, weight) in enumerate(PARTS):
        part_id = f"PART-{i + 1:03d}"
        parts.append({
            "part_id": part_id, "name": name, "hs_code": hs, "category": category,
            "base_unit_cost": cost, "weight_kg": weight, "provenance": config.SYNTHETIC,
        })
        primary = suppliers[i % len(suppliers)]
        links = [primary]
        if i % 4 != 0:  # three of four parts are dual-sourced, across countries
            candidates = [s for s in suppliers
                          if s["country_code"] != primary["country_code"]
                          and s["supplier_id"] != primary["supplier_id"]]
            if candidates:
                links.append(candidates[(i * 5 + 7) % len(candidates)])
        for rank, sup in enumerate(links):
            supplies.append({
                "supplier_id": sup["supplier_id"], "part_id": part_id,
                "rank": rank, "provenance": config.SYNTHETIC,
            })

    # ---- plants + BOM -----------------------------------------------------
    plants = []
    bom: list[dict[str, Any]] = []
    for pi, p in enumerate(PLANTS):
        plant = dict(p)
        plant["country_code"] = "US"
        plant["provenance"] = config.SYNTHETIC
        plants.append(plant)
        chosen = [(pi * 3 + k * 5) % len(PARTS) for k in range(8)]
        for slot, part_idx in enumerate(dict.fromkeys(chosen)):
            qty = int(rng.choice([1, 1, 2, 2, 3, 4]))
            criticality = "A" if slot < 3 else ("B" if slot < 6 else "C")
            bom.append({
                "plant_id": plant["plant_id"], "part_id": parts[part_idx]["part_id"],
                "qty_per_unit": qty, "criticality": criticality,
                "daily_usage": plant["units_per_day"] * qty,
                "provenance": config.SYNTHETIC,
            })

    # ---- inventory -------------------------------------------------------
    inventory = []
    for row in bom:
        days_cover = rng.uniform(2.0, 18.0)
        on_hand = int(row["daily_usage"] * days_cover)
        safety = int(row["daily_usage"] * rng.uniform(2.5, 6.0))
        age_days = 1 if rng.random() > 0.04 else int(rng.randint(18, 45))
        inventory.append({
            "plant_id": row["plant_id"], "part_id": row["part_id"],
            "on_hand": on_hand, "safety_stock": safety,
            "last_updated": (ref - timedelta(days=age_days)).isoformat(),
            "stale": age_days > 14,
            "provenance": config.SYNTHETIC,
        })
    # Stress the data-quality path: one record is always noticeably stale.
    if inventory:
        idx = rng.randrange(len(inventory))
        inventory[idx]["last_updated"] = (ref - timedelta(days=41)).isoformat()
        inventory[idx]["stale"] = True
        inventory[idx]["stale_reason"] = "injected: stale inventory record"

    # ---- orders + shipments ---------------------------------------------
    plant_ids = [p["plant_id"] for p in plants]
    bom_by_plant: dict[str, list[dict[str, Any]]] = {}
    for row in bom:
        bom_by_plant.setdefault(row["plant_id"], []).append(row)
    parts_by_id = {p["part_id"]: p for p in parts}
    sups_by_part: dict[str, list[dict[str, Any]]] = {}
    for link in supplies:
        sup = next(s for s in suppliers if s["supplier_id"] == link["supplier_id"])
        sups_by_part.setdefault(link["part_id"], []).append(sup)

    orders = []
    shipments = []
    parts_by_supplier: dict[str, list[str]] = {}
    for link in supplies:
        parts_by_supplier.setdefault(link["supplier_id"], []).append(link["part_id"])
    bom_by_part: dict[str, list[dict[str, Any]]] = {}
    for row in bom:
        bom_by_part.setdefault(row["part_id"], []).append(row)
    for i in range(200):
        # cycle through all suppliers so every port appears in the order book
        sup = suppliers[i % len(suppliers)]
        candidate_part_ids = [pid for pid in parts_by_supplier.get(sup["supplier_id"], [])
                              if pid in bom_by_part]
        if candidate_part_ids:
            part_id = candidate_part_ids[(i // len(suppliers)) % len(candidate_part_ids)]
            bom_row = bom_by_part[part_id][(i // len(suppliers)) % len(bom_by_part[part_id])]
        else:  # supplier only makes parts outside the BOM: fall back to a BOM supplier
            bom_row = bom[(i * 3) % len(bom)]
            candidate_sups = sups_by_part[bom_row["part_id"]]
            sup = candidate_sups[i % len(candidate_sups)]
        part = parts_by_id[bom_row["part_id"]]
        plant_id = bom_row["plant_id"]
        created_offset = -int(rng.randint(0, 42))
        created = ref + timedelta(days=created_offset)
        lead = sup["lead_time_days"] + int(rng.randint(-2, 5))
        eta = _business_days_offset(created, max(3, lead))
        due = _business_days_offset(ref, int(rng.randint(-6, 72)))
        qty = int(rng.choice([50, 80, 120, 160, 200, 240, 300, 400, 500, 600]))
        unit_price = round(part["base_unit_cost"] * sup["price_index"] * rng.uniform(0.94, 1.07), 2)
        mode = "air" if rng.random() < 0.12 else "sea"
        po_id = f"PO-{10_000 + i}"
        shipment_id = f"SHP-{20_000 + i}"
        priority = {"A": "critical", "B": "high", "C": "normal"}[bom_row["criticality"]]
        plant_row = next(pl for pl in plants if pl["plant_id"] == plant_id)
        # Orders have an origin port and a US discharge gateway. Gateway routing
        # is a synthetic assumption; LA/LB are common gateways for inland plants.
        if i % 4 == 0:
            gateway = "USLAX"
        elif i % 10 == 1:
            gateway = "USLGB"
        else:
            gateway = plant_row["nearest_port"]
        orders.append({
            "po_id": po_id, "supplier_id": sup["supplier_id"], "part_id": part["part_id"],
            "plant_id": plant_id, "port_id": sup["port_id"],
            "gateway_port_id": gateway, "shipment_id": shipment_id,
            "qty": qty, "unit_price": unit_price, "value": round(qty * unit_price, 2),
            "created_at": created.isoformat(), "due_date": due.isoformat(),
            "eta_date": eta.isoformat(), "status": "open", "priority": priority,
            "provenance": config.SYNTHETIC,
        })
        shipments.append({
            "shipment_id": shipment_id, "po_id": po_id, "mode": mode,
            "port_id": sup["port_id"], "origin_country": sup["country_code"],
            "eta_date": eta.isoformat(), "status": "in_transit" if eta >= ref else "delayed",
            "provenance": config.SYNTHETIC,
        })

    dataset = {
        "meta": {
            "seed": seed, "reference_date": ref.isoformat(),
            "generator": "chainguard.synthetic.v1",
            "provenance": config.SYNTHETIC,
            "counts": {
                "suppliers": len(suppliers), "parts": len(parts), "plants": len(plants),
                "ports": len(ports), "bom_rows": len(bom), "orders": len(orders),
                "inventory_rows": len(inventory), "shipments": len(shipments),
            },
            "notes": [
                "Supplier company names are fictional; countries and ports are real.",
                "All orders, inventory, prices, lead times and reliability figures are synthetic.",
            ],
        },
        "ports": ports,
        "suppliers": suppliers,
        "parts": parts,
        "supplies": supplies,
        "plants": plants,
        "bom": bom,
        "inventory": inventory,
        "orders": orders,
        "shipments": shipments,
    }
    return dataset


def save_supply_chain(dataset: dict[str, Any], directory=None) -> dict[str, str]:
    seed = dataset["meta"]["seed"]
    target = directory or config.seed_dir(seed)
    paths = {}
    for key in ("ports", "suppliers", "parts", "supplies", "plants", "bom",
                "inventory", "orders", "shipments"):
        paths[key] = str(write_json(target / f"{key}.json", dataset[key]))
    paths["meta"] = str(write_json(target / "meta.json", dataset["meta"]))
    approved = [s["supplier_id"] for s in dataset["suppliers"] if s["approved_vendor"]]
    paths["approved_vendors"] = str(write_json(config.APPROVED_VENDORS_FILE, approved))
    return paths


def load_supply_chain(seed: int = 7) -> dict[str, Any]:
    from ..util import read_json

    base = config.seed_dir(seed)
    if not (base / "meta.json").exists():
        ds = generate_supply_chain(seed)
        save_supply_chain(ds)
        return ds
    out: dict[str, Any] = {"meta": read_json(base / "meta.json")}
    for key in ("ports", "suppliers", "parts", "supplies", "plants", "bom",
                "inventory", "orders", "shipments"):
        out[key] = read_json(base / f"{key}.json", [])
    return out


def port_index(dataset: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["port_id"]: p for p in dataset["ports"]}


def supplier_index(dataset: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["supplier_id"]: s for s in dataset["suppliers"]}


def plant_index(dataset: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["plant_id"]: p for p in dataset["plants"]}


def part_index(dataset: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["part_id"]: p for p in dataset["parts"]}


def supplier_part_links(dataset: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for link in dataset["supplies"]:
        out.setdefault(link["part_id"], []).append(link["supplier_id"])
    return out


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(a)), 1)
