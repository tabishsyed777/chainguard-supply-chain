"""Mock ERP/TMS state and mutation service (FastAPI-exposed in erp/api.py)."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .. import config
from ..util import parse_date, read_json, write_json
from .audit import AuditLog

ERP_DDL = """
CREATE TABLE IF NOT EXISTS purchase_orders (
    po_id TEXT PRIMARY KEY,
    supplier_id TEXT NOT NULL,
    part_id TEXT NOT NULL,
    plant_id TEXT NOT NULL,
    port_id TEXT NOT NULL,
    qty INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    value REAL NOT NULL,
    due_date TEXT NOT NULL,
    eta_date TEXT NOT NULL,
    status TEXT NOT NULL,
    priority TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'seed',
    justification TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS shipments (
    shipment_id TEXT PRIMARY KEY,
    po_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    port_id TEXT NOT NULL,
    eta_date TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory (
    plant_id TEXT NOT NULL,
    part_id TEXT NOT NULL,
    on_hand INTEGER NOT NULL,
    safety_stock INTEGER NOT NULL,
    last_updated TEXT NOT NULL,
    PRIMARY KEY (plant_id, part_id)
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    po_id TEXT,
    amount REAL NOT NULL,
    vendor_id TEXT,
    country TEXT,
    policy_rule TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    requested_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT,
    justification TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
"""


class ERPService:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(ERP_DDL)
        self.audit = AuditLog(self.conn)
        self.lock = threading.RLock()
        self._init_counters()

    # ------------------------------------------------------------------
    def _init_counters(self) -> None:
        self.conn.execute("INSERT OR IGNORE INTO counters VALUES ('po', 20000)")
        self.conn.execute("INSERT OR IGNORE INTO counters VALUES ('approval', 1000)")
        self.conn.commit()

    def _next(self, name: str) -> int:
        self.conn.execute("UPDATE counters SET value = value + 1 WHERE name=?", (name,))
        row = self.conn.execute("SELECT value FROM counters WHERE name=?", (name,)).fetchone()
        return int(row["value"])

    def seed(self, dataset: dict[str, Any], reference_date: date | None = None) -> None:
        """Load the synthetic ERP state. Stale inventory is corrected here."""
        ref = reference_date or parse_date(dataset["meta"]["reference_date"])
        with self.lock:
            for po in dataset["orders"]:
                self.conn.execute(
                    """INSERT OR REPLACE INTO purchase_orders(po_id, supplier_id, part_id,
                       plant_id, port_id, qty, unit_price, value, due_date, eta_date, status,
                       priority, source, version, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'seed',1,?)""",
                    (po["po_id"], po["supplier_id"], po["part_id"], po["plant_id"],
                     po["port_id"], po["qty"], po["unit_price"], po["value"],
                     po["due_date"], po["eta_date"], po["status"], po["priority"],
                     datetime.now(timezone.utc).isoformat()),
                )
            for shp in dataset["shipments"]:
                self.conn.execute(
                    "INSERT OR REPLACE INTO shipments VALUES (?,?,?,?,?,?)",
                    (shp["shipment_id"], shp["po_id"], shp["mode"], shp["port_id"],
                     shp["eta_date"], shp["status"]),
                )
            for inv in dataset["inventory"]:
                on_hand = int(inv["on_hand"])
                last_updated = inv["last_updated"]
                if inv.get("stale"):
                    # The operational record is fresher (and lower) than the stale
                    # analytic snapshot the agent first sees.
                    on_hand = int(on_hand * 0.80)
                    last_updated = ref.isoformat()
                self.conn.execute(
                    "INSERT OR REPLACE INTO inventory VALUES (?,?,?,?,?)",
                    (inv["plant_id"], inv["part_id"], on_hand, int(inv["safety_stock"]),
                     last_updated),
                )
            self.conn.commit()
            self.audit.append(
                task_id="SYSTEM", actor="erp_seed", action="seed_erp",
                payload={"orders": len(dataset["orders"]), "inventory": len(dataset["inventory"])},
                justification="Initialise mock ERP/TMS from the seeded synthetic dataset.",
            )

    # ------------------------------------------------------------------
    def get_inventory(self, plant_id: str, part_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM inventory WHERE plant_id=? AND part_id=?", (plant_id, part_id)
        ).fetchone()
        return dict(row) if row else None

    def inventory(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM inventory").fetchall()]

    def order(self, po_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM purchase_orders WHERE po_id=?", (po_id,)).fetchone()
        return dict(row) if row else None

    def orders(self, status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM purchase_orders"
        args: tuple = ()
        if status:
            sql += " WHERE status=?"
            args = (status,)
        return [dict(r) for r in self.conn.execute(sql + " ORDER BY po_id", args).fetchall()]

    def shipments(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM shipments ORDER BY shipment_id")]

    def approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM approvals"
        args: tuple = ()
        if status:
            sql += " WHERE status=?"
            args = (status,)
        rows = self.conn.execute(sql + " ORDER BY requested_at", args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d["payload"])
            out.append(d)
        return out

    # ------------------------------------------------------------------
    # mutations (each writes exactly one audit entry)
    # ------------------------------------------------------------------
    def create_purchase_order(
        self, *, task_id: str, actor: str, supplier_id: str, part_id: str, plant_id: str,
        port_id: str, qty: int, unit_price: float, due_date: str, justification: str,
        policy_decision: dict[str, Any] | None = None, priority: str = "high",
    ) -> dict[str, Any]:
        with self.lock:
            try:
                po_id = f"PO-{self._next('po')}"
                value = round(qty * unit_price, 2)
                now = datetime.now(timezone.utc).isoformat()
                self.conn.execute(
                    """INSERT INTO purchase_orders(po_id, supplier_id, part_id, plant_id, port_id,
                       qty, unit_price, value, due_date, eta_date, status, priority, source,
                       justification, version, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,'open',?,'recovery',?,1,?)""",
                    (po_id, supplier_id, part_id, plant_id, port_id, qty, unit_price, value,
                     due_date, due_date, priority, justification, now),
                )
                shipment_id = f"SHP-R{po_id.split('-')[1]}"
                self.conn.execute(
                    "INSERT INTO shipments VALUES (?,?,?,?,?,?)",
                    (shipment_id, po_id, "air", port_id, due_date, "booked"),
                )
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
            entry = self.audit.append(
                task_id=task_id, actor=actor, action="create_purchase_order",
                payload={"po_id": po_id, "supplier_id": supplier_id, "part_id": part_id,
                         "qty": qty, "unit_price": unit_price, "value": value,
                         "due_date": due_date},
                justification=justification, policy_decision=policy_decision,
            )
            return {**self.order(po_id), "audit_id": entry["entry_id"]}

    def expedite_order(self, *, task_id: str, actor: str, po_id: str, new_eta: str,
                       justification: str, policy_decision: dict[str, Any] | None = None,
                       fee: float = 0.0) -> dict[str, Any]:
        with self.lock:
            before = self.order(po_id)
            if not before:
                raise KeyError(f"unknown PO {po_id}")
            self.conn.execute(
                "UPDATE purchase_orders SET eta_date=?, version=version+1, updated_at=? WHERE po_id=?",
                (new_eta, datetime.now(timezone.utc).isoformat(), po_id),
            )
            self.conn.execute(
                "UPDATE shipments SET eta_date=?, status='expedited' WHERE po_id=?", (new_eta, po_id))
            self.conn.commit()
            entry = self.audit.append(
                task_id=task_id, actor=actor, action="expedite_order",
                payload={"po_id": po_id, "old_eta": before["eta_date"], "new_eta": new_eta,
                         "fee": fee},
                justification=justification, policy_decision=policy_decision,
            )
            return {**self.order(po_id), "audit_id": entry["entry_id"]}

    def reroute_shipment(self, *, task_id: str, actor: str, po_id: str, new_port: str,
                         justification: str, policy_decision: dict[str, Any] | None = None,
                         fee: float = 0.0) -> dict[str, Any]:
        with self.lock:
            before = self.order(po_id)
            if not before:
                raise KeyError(f"unknown PO {po_id}")
            self.conn.execute(
                "UPDATE purchase_orders SET port_id=?, version=version+1, updated_at=? WHERE po_id=?",
                (new_port, datetime.now(timezone.utc).isoformat(), po_id),
            )
            self.conn.execute(
                "UPDATE shipments SET port_id=?, status='rerouted' WHERE po_id=?", (new_port, po_id))
            self.conn.commit()
            entry = self.audit.append(
                task_id=task_id, actor=actor, action="reroute_shipment",
                payload={"po_id": po_id, "old_port": before["port_id"], "new_port": new_port,
                         "fee": fee},
                justification=justification, policy_decision=policy_decision,
            )
            return {**self.order(po_id), "audit_id": entry["entry_id"]}

    def transfer_inventory(self, *, task_id: str, actor: str, from_plant: str, to_plant: str,
                           part_id: str, qty: int, justification: str,
                           policy_decision: dict[str, Any] | None = None,
                           fee: float = 0.0) -> dict[str, Any]:
        with self.lock:
            src = self.get_inventory(from_plant, part_id)
            dst = self.get_inventory(to_plant, part_id)
            if not src or src["on_hand"] < qty:
                raise ValueError("insufficient source inventory")
            self.conn.execute(
                "UPDATE inventory SET on_hand = on_hand - ? WHERE plant_id=? AND part_id=?",
                (qty, from_plant, part_id))
            if dst:
                self.conn.execute(
                    "UPDATE inventory SET on_hand = on_hand + ? WHERE plant_id=? AND part_id=?",
                    (qty, to_plant, part_id))
            else:
                self.conn.execute(
                    "INSERT INTO inventory VALUES (?,?,?,?,?)",
                    (to_plant, part_id, qty, 0, date.today().isoformat()))
            self.conn.commit()
            entry = self.audit.append(
                task_id=task_id, actor=actor, action="transfer_inventory",
                payload={"from_plant": from_plant, "to_plant": to_plant, "part_id": part_id,
                         "qty": qty, "fee": fee},
                justification=justification, policy_decision=policy_decision,
            )
            return {"from_plant": from_plant, "to_plant": to_plant, "part_id": part_id,
                    "qty": qty, "audit_id": entry["entry_id"]}

    def update_order_status(self, *, task_id: str, actor: str, po_id: str, status: str,
                            justification: str,
                            policy_decision: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.lock:
            before = self.order(po_id)
            if not before:
                raise KeyError(f"unknown PO {po_id}")
            self.conn.execute(
                "UPDATE purchase_orders SET status=?, version=version+1, updated_at=? WHERE po_id=?",
                (status, datetime.now(timezone.utc).isoformat(), po_id),
            )
            self.conn.commit()
            entry = self.audit.append(
                task_id=task_id, actor=actor, action="update_order_status",
                payload={"po_id": po_id, "old_status": before["status"], "new_status": status},
                justification=justification, policy_decision=policy_decision,
            )
            return {**self.order(po_id), "audit_id": entry["entry_id"]}

    def create_approval(self, *, task_id: str, policy_decision: dict[str, Any],
                        payload: dict[str, Any], justification: str) -> dict[str, Any]:
        with self.lock:
            approval_id = f"APR-{self._next('approval')}"
            self.conn.execute(
                """INSERT INTO approvals(approval_id, task_id, action_type, po_id, amount,
                   vendor_id, country, policy_rule, status, requested_at, justification, payload)
                   VALUES (?,?,?,?,?,?,?,?,'pending',?,?,?)""",
                (approval_id, task_id, payload.get("action_type", "unknown"),
                 payload.get("po_id"), float(payload.get("amount", 0)),
                 payload.get("vendor_id"), payload.get("country"),
                 policy_decision.get("rule_id", ""), datetime.now(timezone.utc).isoformat(),
                 justification, json.dumps(payload, default=str)),
            )
            self.conn.commit()
            entry = self.audit.append(
                task_id=task_id, actor="recovery_agent", action="request_approval",
                payload={"approval_id": approval_id, **payload},
                justification=justification, policy_decision=policy_decision,
            )
            return {"approval_id": approval_id, "status": "pending",
                    "audit_id": entry["entry_id"]}

    def decide_approval(self, approval_id: str, approve: bool, decided_by: str,
                        task_id: str = "HUMAN") -> dict[str, Any]:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)).fetchone()
            if not row:
                raise KeyError(f"unknown approval {approval_id}")
            if row["status"] != "pending":
                raise ValueError(f"approval {approval_id} is already {row['status']}")
            status = "approved" if approve else "rejected"
            self.conn.execute(
                "UPDATE approvals SET status=?, decided_at=?, decided_by=? WHERE approval_id=?",
                (status, datetime.now(timezone.utc).isoformat(), decided_by, approval_id),
            )
            self.conn.commit()
            self.audit.append(
                task_id=task_id, actor=decided_by,
                action=f"approval_{status}",
                payload={"approval_id": approval_id, "amount": row["amount"],
                         "po_id": row["po_id"]},
                justification=f"Human {decided_by} {status} request {approval_id}.",
            )
            return {"approval_id": approval_id, "status": status, "decided_by": decided_by}

    # ------------------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        return {
            "purchase_orders": {o["po_id"]: o for o in self.orders()},
            "shipments": {s["shipment_id"]: s for s in self.shipments()},
            "inventory": {f"{r['plant_id']}/{r['part_id']}": r for r in self.inventory()},
            "approvals": {a["approval_id"]: a for a in self.approvals()},
        }

    def audit_entries(self, task_id: str | None = None) -> list[dict[str, Any]]:
        return self.audit.entries(task_id)

    def verify_audit(self) -> tuple[bool, str | None]:
        return self.audit.verify_chain()

    def save_state(self, path: str | Path) -> Path:
        return write_json(path, self.snapshot())
