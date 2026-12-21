"""Task registration for the "respond to this disruption" adapter."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class TaskSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    grader: str
    tags: list[str] = field(default_factory=list)


REGISTRY: dict[str, TaskSpec] = {}


def register(spec: TaskSpec) -> TaskSpec:
    REGISTRY[spec.name] = spec
    return spec


def get(name: str) -> TaskSpec:
    if name not in REGISTRY:
        raise KeyError(f"unknown task {name}; available: {sorted(REGISTRY)}")
    return REGISTRY[name]


def list_tasks() -> list[TaskSpec]:
    return [REGISTRY[k] for k in sorted(REGISTRY)]


RESPOND_TO_DISRUPTION = register(TaskSpec(
    name="respond_to_disruption",
    description=("Ingest a disruption signal, analyse impact, choose a recovery plan, "
                 "negotiate with suppliers, enforce policy and execute against the mock ERP/TMS."),
    input_schema={
        "type": "object",
        "properties": {
            "seed": {"type": "integer"},
            "events": {"type": "array", "items": {"type": "object"}},
            "scenario_id": {"type": "string"},
        },
        "required": ["seed", "events"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "actions": {"type": "array"},
            "erp_diff": {"type": "object"},
            "audit_verified": {"type": "boolean"},
            "score": {"type": "number"},
        },
    },
    grader="chainguard.adapter.grader.grade_respond_to_disruption",
    tags=["supply-chain", "disruption", "erp", "policy"],
))
