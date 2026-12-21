"""Append-only, hash-chained audit log.

Each entry's hash covers the previous hash plus the canonical JSON of the
entry, so tampering breaks verification. SQLite triggers reject UPDATE/DELETE.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from ..util import sha256_text

GENESIS = "0" * 64

AUDIT_DDL = """
CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY,
    entry_id TEXT NOT NULL UNIQUE,
    ts TEXT NOT NULL,
    task_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    payload TEXT NOT NULL,
    policy_decision TEXT,
    justification TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update
BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete
BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
"""


def _canonical(entry: dict[str, Any]) -> str:
    return json.dumps(entry, sort_keys=True, separators=(",", ":"), default=str)


class AuditLog:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.executescript(AUDIT_DDL)

    def append(self, task_id: str, actor: str, action: str, payload: dict[str, Any],
               justification: str, policy_decision: dict[str, Any] | None = None) -> dict[str, Any]:
        if not justification.strip():
            raise ValueError("audit entries require a justification")
        row = self.conn.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM audit_log").fetchone()
        seq = int(row["m"]) + 1
        prev = self.conn.execute(
            "SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        prev_hash = prev["entry_hash"] if prev else GENESIS
        entry = {
            "seq": seq,
            "entry_id": f"AUD-{seq:06d}",
            "ts": datetime.now(timezone.utc).isoformat(),
            "task_id": task_id,
            "actor": actor,
            "action": action,
            "payload": payload,
            "policy_decision": policy_decision,
            "justification": justification,
            "prev_hash": prev_hash,
        }
        entry["entry_hash"] = sha256_text(prev_hash + _canonical(entry))
        self.conn.execute(
            """INSERT INTO audit_log(seq, entry_id, ts, task_id, actor, action, payload,
                   policy_decision, justification, prev_hash, entry_hash)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (seq, entry["entry_id"], entry["ts"], task_id, actor, action,
             json.dumps(payload, default=str), json.dumps(policy_decision, default=str)
             if policy_decision is not None else None,
             justification, prev_hash, entry["entry_hash"]),
        )
        self.conn.commit()
        return entry

    def entries(self, task_id: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM audit_log"
        args: tuple = ()
        if task_id:
            sql += " WHERE task_id=?"
            args = (task_id,)
        sql += " ORDER BY seq"
        rows = self.conn.execute(sql, args).fetchall()
        return [self._row(r) for r in rows]

    def last_hash(self) -> str:
        row = self.conn.execute(
            "SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        return row["entry_hash"] if row else GENESIS

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        out["payload"] = json.loads(out["payload"]) if out["payload"] else {}
        out["policy_decision"] = (
            json.loads(out["policy_decision"]) if out["policy_decision"] else None)
        return out

    @staticmethod
    def verify(entries: list[dict[str, Any]]) -> tuple[bool, str | None]:
        prev = GENESIS
        for entry in entries:
            body = {k: v for k, v in entry.items() if k != "entry_hash"}
            expected = sha256_text(prev + _canonical(body))
            if body["prev_hash"] != prev:
                return False, f"broken link at {entry['entry_id']}"
            if expected != entry["entry_hash"]:
                return False, f"hash mismatch at {entry['entry_id']}"
            prev = entry["entry_hash"]
        return True, None

    def verify_chain(self) -> tuple[bool, str | None]:
        return self.verify(self.entries())
