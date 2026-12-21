"""Failure injection switches used by scenarios, tests and the eval harness."""

from __future__ import annotations

from dataclasses import dataclass, field


class ToolTimeout(RuntimeError):
    """Raised to simulate an external tool timing out."""


class SupplierUnresponsive(RuntimeError):
    """Raised when a simulated supplier stops answering."""


@dataclass
class FaultInjector:
    conflicting_news: bool = False
    unresponsive_supplier: bool = False
    stale_inventory: bool = False
    tool_timeout: bool = False
    seed: int = 0
    fired: list[str] = field(default_factory=list)
    stalled_supplier: str | None = None

    def maybe_timeout(self, tool: str) -> None:
        """Raise exactly once for the configured tool when enabled."""
        if self.tool_timeout and tool not in self.fired:
            self.fired.append(tool)
            raise ToolTimeout(f"injected timeout while calling {tool}")

    def supplier_should_stall(self, round_no: int, supplier_id: str) -> bool:
        """One supplier goes silent from round 2 onwards."""
        if not self.unresponsive_supplier or round_no < 2:
            return False
        if self.stalled_supplier is None:
            self.stalled_supplier = supplier_id
            self.fired.append(f"supplier_stall:{supplier_id}")
        return self.stalled_supplier == supplier_id

    def as_dict(self) -> dict:
        return {
            "conflicting_news": self.conflicting_news,
            "unresponsive_supplier": self.unresponsive_supplier,
            "stale_inventory": self.stale_inventory,
            "tool_timeout": self.tool_timeout,
            "fired": list(self.fired),
            "stalled_supplier": self.stalled_supplier,
            "seed": self.seed,
        }
