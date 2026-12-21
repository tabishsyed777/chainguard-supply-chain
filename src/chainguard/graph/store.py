"""Supply-chain graph store.

Backend: SQLite with recursive CTEs. The schema (``nodes`` / ``edges``) and the
traversal SQL are deliberately Postgres-compatible; ``docs/graph.md`` contains
the equivalent Neo4j Cypher. Nodes: Supplier, Port, Part, Plant, Order (plus
Country, a documented extension). Edges: supplies, ships_via, requires (plus
delivers_to / located_in, documented extensions).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from .. import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    props TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS edges (
    src_id TEXT NOT NULL,
    dst_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    props TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (src_id, dst_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src_id);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst_id);
CREATE INDEX IF NOT EXISTS idx_edges_kind ON edges(kind);
CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def _dumps(value: Any) -> str:
    return json.dumps(value, default=str)


def _loads(value: str | None) -> Any:
    return json.loads(value) if value else {}


class GraphStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # ------------------------------------------------------------------
    # construction
    # ------------------------------------------------------------------
    def add_node(self, node_id: str, kind: str, label: str, **props: Any) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO nodes(id, kind, label, props) VALUES (?,?,?,?)",
            (node_id, kind, label, _dumps(props)),
        )

    def add_edge(self, src: str, dst: str, kind: str, **props: Any) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO edges(src_id, dst_id, kind, props) VALUES (?,?,?,?)",
            (src, dst, kind, _dumps(props)),
        )

    def commit(self) -> None:
        self.conn.commit()

    def build_from_dataset(
        self,
        dataset: dict[str, Any],
        trade_links: list[dict[str, Any]] | None = None,
    ) -> "GraphStore":
        self.conn.executescript("DELETE FROM nodes; DELETE FROM edges; DELETE FROM meta;")
        suppliers = {s["supplier_id"]: s for s in dataset["suppliers"]}
        trade = {(t["supplier_id"], t["part_id"]): t for t in (trade_links or [])}

        countries: dict[str, str] = {}
        for port in dataset["ports"]:
            countries.setdefault(port["country_code"], port["country"])
            self.add_node(port["port_id"], "Port", port["name"],
                          country_code=port["country_code"], lat=port["lat"], lon=port["lon"],
                          congestion_index=port.get("congestion_index"),
                          turnaround_days=port.get("turnaround_days"))
        for cc, name in countries.items():
            self.add_node(cc, "Country", name)
        for port in dataset["ports"]:
            self.add_edge(port["port_id"], port["country_code"], "located_in")
        for sup in dataset["suppliers"]:
            self.add_node(sup["supplier_id"], "Supplier", sup["name"],
                          country_code=sup["country_code"], port_id=sup["port_id"],
                          lead_time_days=sup["lead_time_days"], reliability=sup["reliability"],
                          approved_vendor=sup["approved_vendor"], tier=sup["tier"],
                          capacity_units=sup["capacity_units"],
                          price_index=sup["price_index"])
            self.add_edge(sup["supplier_id"], sup["port_id"], "ships_via")
            self.add_edge(sup["supplier_id"], sup["country_code"], "located_in")
        for part in dataset["parts"]:
            self.add_node(part["part_id"], "Part", part["name"],
                          hs_code=part["hs_code"], category=part["category"],
                          base_unit_cost=part["base_unit_cost"])
        for link in dataset["supplies"]:
            sup = suppliers[link["supplier_id"]]
            t = trade.get((link["supplier_id"], link["part_id"]), {})
            self.add_edge(link["supplier_id"], link["part_id"], "supplies",
                          rank=link["rank"], lead_time_days=sup["lead_time_days"],
                          unit_price_index=sup["price_index"],
                          bilateral_import_value_usd=t.get("bilateral_import_value_usd"),
                          hs_code=t.get("hs_code"), trade_period=t.get("period"),
                          trade_provenance=t.get("provenance"))
        for plant in dataset["plants"]:
            self.add_node(plant["plant_id"], "Plant", plant["name"],
                          city=plant["city"], state=plant["state"],
                          daily_revenue=plant["daily_revenue"],
                          units_per_day=plant["units_per_day"],
                          lat=plant["lat"], lon=plant["lon"],
                          nearest_port=plant["nearest_port"])
            self.add_edge(plant["plant_id"], "US", "located_in")
        for row in dataset["bom"]:
            self.add_edge(row["plant_id"], row["part_id"], "requires",
                          qty_per_unit=row["qty_per_unit"], criticality=row["criticality"],
                          daily_usage=row["daily_usage"])
        for order in dataset["orders"]:
            self.add_node(order["po_id"], "Order", order["po_id"],
                          supplier_id=order["supplier_id"], part_id=order["part_id"],
                          plant_id=order["plant_id"], port_id=order["port_id"],
                          qty=order["qty"], value=order["value"],
                          due_date=order["due_date"], eta_date=order["eta_date"],
                          status=order["status"], priority=order["priority"],
                          unit_price=order["unit_price"])
            self.add_edge(order["supplier_id"], order["po_id"], "supplies")
            self.add_edge(order["po_id"], order["part_id"], "requires")
            self.add_edge(order["po_id"], order["port_id"], "ships_via")
            if order.get("gateway_port_id"):
                self.add_edge(order["po_id"], order["gateway_port_id"], "ships_via",
                              leg="gateway")
            self.add_edge(order["po_id"], order["plant_id"], "delivers_to")
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES ('seed', ?)",
                          (str(dataset["meta"]["seed"]),))
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES ('built_at', ?)",
                          (str(dataset["meta"].get("reference_date")),))
        self.commit()
        return self

    # ------------------------------------------------------------------
    # reads
    # ------------------------------------------------------------------
    def node(self, node_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM nodes WHERE id=?", (node_id,)).fetchone()
        if not row:
            return None
        return {"id": row["id"], "kind": row["kind"], "label": row["label"],
                "props": _loads(row["props"])}

    def nodes(self, kind: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM nodes"
        args: tuple = ()
        if kind:
            sql += " WHERE kind=?"
            args = (kind,)
        rows = self.conn.execute(sql, args).fetchall()
        return [{"id": r["id"], "kind": r["kind"], "label": r["label"],
                 "props": _loads(r["props"])} for r in rows]

    def edges(self, kind: str | None = None, src: str | None = None,
              dst: str | None = None) -> list[dict[str, Any]]:
        clauses, args = [], []
        for column, value in (("kind", kind), ("src_id", src), ("dst_id", dst)):
            if value is not None:
                clauses.append(f"{column}=?")
                args.append(value)
        sql = "SELECT * FROM edges"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        rows = self.conn.execute(sql, tuple(args)).fetchall()
        return [{"src": r["src_id"], "dst": r["dst_id"], "kind": r["kind"],
                 "props": _loads(r["props"])} for r in rows]

    def traverse(
        self,
        start_ids: Iterable[str],
        direction: str = "out",
        edge_kinds: Iterable[str] | None = None,
        max_depth: int = 3,
        node_kinds: Iterable[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Recursive traversal with cycle protection (SQLite recursive CTE)."""
        start = list(dict.fromkeys(start_ids))
        if not start:
            return []
        placeholders = ",".join("?" * len(start))
        kinds = list(edge_kinds or [])
        kind_clause = ""
        args: list[Any] = [*start, max_depth]
        if kinds:
            kind_clause = f"AND e.kind IN ({','.join('?' * len(kinds))})"
            args.extend(kinds)
        join = "e.src_id = r.id" if direction == "out" else "e.dst_id = r.id"
        nxt = "e.dst_id" if direction == "out" else "e.src_id"
        sql = f"""
        WITH RECURSIVE reach(id, depth, path) AS (
            SELECT id, 0, '>' || id || '>' FROM nodes WHERE id IN ({placeholders})
            UNION ALL
            SELECT {nxt}, r.depth + 1, r.path || {nxt} || '>'
            FROM reach r
            JOIN edges e ON {join}
            WHERE r.depth < ? {kind_clause}
              AND instr(r.path, '>' || {nxt} || '>') = 0
        )
        SELECT DISTINCT n.id, n.kind, n.label, n.props, reach.depth
        FROM reach JOIN nodes n ON n.id = reach.id
        ORDER BY reach.depth, n.id
        """
        rows = self.conn.execute(sql, tuple(args)).fetchall()
        out = []
        allowed = set(node_kinds or [])
        for r in rows:
            if allowed and r["kind"] not in allowed:
                continue
            out.append({"id": r["id"], "kind": r["kind"], "label": r["label"],
                        "props": _loads(r["props"]), "depth": r["depth"]})
        return out

    # ---- named impact queries -----------------------------------------
    def orders_through_ports(self, port_ids: Iterable[str]) -> list[dict[str, Any]]:
        ports = list(port_ids)
        if not ports:
            return []
        ph = ",".join("?" * len(ports))
        sql = f"""
        SELECT DISTINCT n.id, n.label, n.props
        FROM edges e
        JOIN nodes n ON n.id = e.src_id AND n.kind = 'Order'
        WHERE e.kind = 'ships_via' AND e.dst_id IN ({ph})
        """
        rows = self.conn.execute(sql, tuple(ports)).fetchall()
        return [{"id": r["id"], "label": r["label"], "props": _loads(r["props"])} for r in rows]

    def orders_from_countries(self, country_codes: Iterable[str]) -> list[dict[str, Any]]:
        countries = list(country_codes)
        if not countries:
            return []
        ph = ",".join("?" * len(countries))
        sql = f"""
        SELECT DISTINCT o.id, o.label, o.props
        FROM edges in_c
        JOIN nodes c ON c.id = in_c.dst_id AND c.kind = 'Country'
        JOIN nodes s ON s.id = in_c.src_id AND s.kind = 'Supplier'
        JOIN edges sup ON sup.src_id = s.id AND sup.kind = 'supplies'
        JOIN nodes o ON o.id = sup.dst_id AND o.kind = 'Order'
        WHERE in_c.kind = 'located_in' AND c.id IN ({ph})
        """
        rows = self.conn.execute(sql, tuple(countries)).fetchall()
        return [{"id": r["id"], "label": r["label"], "props": _loads(r["props"])} for r in rows]

    def suppliers_for_orders(self, order_ids: Iterable[str]) -> list[dict[str, Any]]:
        orders = list(order_ids)
        if not orders:
            return []
        ph = ",".join("?" * len(orders))
        sql = f"""
        SELECT DISTINCT s.id, s.label, s.props
        FROM edges e JOIN nodes s ON s.id = e.src_id AND s.kind='Supplier'
        WHERE e.kind='supplies' AND e.dst_id IN ({ph})
        """
        rows = self.conn.execute(sql, tuple(orders)).fetchall()
        return [{"id": r["id"], "label": r["label"], "props": _loads(r["props"])} for r in rows]

    def dependent_plant_parts(self, order_ids: Iterable[str]) -> list[dict[str, Any]]:
        """Plant/part pairs that consume the parts on affected orders."""
        orders = list(order_ids)
        if not orders:
            return []
        ph = ",".join("?" * len(orders))
        sql = f"""
        SELECT DISTINCT pl.id AS plant_id, pt.id AS part_id, req.props AS bom_props
        FROM nodes o
        JOIN edges op ON op.src_id = o.id AND op.kind='requires'
        JOIN nodes pt ON pt.id = op.dst_id AND pt.kind='Part'
        JOIN edges req ON req.dst_id = pt.id AND req.kind='requires'
        JOIN nodes pl ON pl.id = req.src_id AND pl.kind='Plant'
        WHERE o.id IN ({ph})
        """
        rows = self.conn.execute(sql, tuple(orders)).fetchall()
        return [{"plant_id": r["plant_id"], "part_id": r["part_id"],
                 "bom": _loads(r["bom_props"])} for r in rows]

    def orders_for_plant_part(self, plant_id: str, part_id: str) -> list[dict[str, Any]]:
        sql = """
        SELECT DISTINCT o.id, o.label, o.props FROM nodes o
        JOIN edges e1 ON e1.src_id = o.id AND e1.kind='requires' AND e1.dst_id=?
        JOIN edges e2 ON e2.src_id = o.id AND e2.kind='delivers_to' AND e2.dst_id=?
        """
        rows = self.conn.execute(sql, (part_id, plant_id)).fetchall()
        return [{"id": r["id"], "label": r["label"], "props": _loads(r["props"])} for r in rows]

    def supplier_alternates(self, part_id: str, exclude_countries: Iterable[str] = (),
                            approved_only: bool = True) -> list[dict[str, Any]]:
        excluded = set(exclude_countries)
        sql = """
        SELECT s.id, s.label, s.props, e.props AS link_props
        FROM edges e JOIN nodes s ON s.id=e.src_id
        WHERE e.kind='supplies' AND e.dst_id=? AND s.kind='Supplier'
        """
        rows = self.conn.execute(sql, (part_id,)).fetchall()
        out = []
        for r in rows:
            props = _loads(r["props"])
            if approved_only and not props.get("approved_vendor", False):
                continue
            if props.get("country_code") in excluded:
                continue
            out.append({"id": r["id"], "label": r["label"], "props": props,
                        "link": _loads(r["link_props"])})
        return out

    def impact_subgraph(self, port_ids: Iterable[str], country_ids: Iterable[str],
                        max_orders: int = 12) -> dict[str, Any]:
        """Nodes/edges for the React Flow impact view."""
        orders = {o["id"]: o for o in self.orders_through_ports(port_ids)}
        for o in self.orders_from_countries(country_ids):
            orders.setdefault(o["id"], o)
        order_ids = sorted(orders)[:max_orders]
        keep: set[str] = set(port_ids) | set(country_ids) | set(order_ids)
        edges: list[dict[str, Any]] = []
        if order_ids:
            ph = ",".join("?" * len(order_ids))
            rows = self.conn.execute(
                f"SELECT * FROM edges WHERE src_id IN ({ph}) OR dst_id IN ({ph})",
                tuple(order_ids) * 2,
            ).fetchall()
            for r in rows:
                edges.append({"src": r["src_id"], "dst": r["dst_id"], "kind": r["kind"],
                              "props": _loads(r["props"])})
                keep.add(r["src_id"])
                keep.add(r["dst_id"])
        nodes = [n for n in self.nodes() if n["id"] in keep]
        return {"nodes": nodes, "edges": edges, "order_ids": order_ids}

    def to_react_flow(self, subgraph: dict[str, Any]) -> dict[str, Any]:
        kind_style = {
            "Supplier": {"bg": "#1d4ed8", "color": "#fff"},
            "Port": {"bg": "#0e7490", "color": "#fff"},
            "Part": {"bg": "#7c3aed", "color": "#fff"},
            "Plant": {"bg": "#be123c", "color": "#fff"},
            "Order": {"bg": "#f59e0b", "color": "#111"},
            "Country": {"bg": "#374151", "color": "#fff"},
        }
        nodes = [
            {
                "id": n["id"],
                "data": {"label": f"{n['label']}", "kind": n["kind"], "props": n["props"]},
                "position": {"x": (i % 6) * 220, "y": (i // 6) * 140},
                "style": kind_style.get(n["kind"], {"bg": "#6b7280", "color": "#fff"}),
            }
            for i, n in enumerate(subgraph["nodes"])
        ]
        edges = [
            {"id": f"{e['src']}->{e['dst']}:{e['kind']}", "source": e["src"],
             "target": e["dst"], "label": e["kind"]}
            for e in subgraph["edges"]
        ]
        return {"nodes": nodes, "edges": edges}

    def stats(self) -> dict[str, Any]:
        n = self.conn.execute("SELECT COUNT(*) AS c FROM nodes").fetchone()["c"]
        e = self.conn.execute("SELECT COUNT(*) AS c FROM edges").fetchone()["c"]
        by_kind = {r["kind"]: r["c"] for r in self.conn.execute(
            "SELECT kind, COUNT(*) AS c FROM nodes GROUP BY kind").fetchall()}
        return {"nodes": n, "edges": e, "nodes_by_kind": by_kind}

    def close(self) -> None:
        self.conn.close()


def build_graph_for_seed(seed: int = 7, dataset: dict[str, Any] | None = None,
                         trade_links: list[dict[str, Any]] | None = None) -> GraphStore:
    from ..data.synthetic import load_supply_chain

    ds = dataset or load_supply_chain(seed)
    if trade_links is None:
        from ..data.trade import build_trade_links, fetch_us_imports, save_snapshot

        countries = sorted({s["country_code"] for s in ds["suppliers"]})
        hs = sorted({p["hs_code"] for p in ds["parts"]})
        flows = fetch_us_imports(hs, countries)
        trade_links = build_trade_links(ds, flows)
        save_snapshot(flows)
    store = GraphStore(config.db_path(seed))
    store.build_from_dataset(ds, trade_links)
    return store
