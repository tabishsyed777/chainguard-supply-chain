"""Execute and grade one registered "respond_to_disruption" task."""

from __future__ import annotations

from datetime import date

from .. import config
from ..agents.orchestrator import ChainGuardPipeline
from ..agents.policy import PolicyEngine
from ..erp.store import ERPService
from ..eval.runner import ensure_dataset
from ..eval.scenarios import build_scenarios
from ..faults import FaultInjector
from ..graph.store import build_graph_for_seed
from ..util import parse_date
from .grader import GradeReport, grade_respond_to_disruption
from .tasks import get


def run_task(seed: int = 7, scenario_id: str = "SCN-01",
             reference_date: date | None = None) -> GradeReport:
    get("respond_to_disruption")  # validates registration
    ref = reference_date or config.today()
    dataset = ensure_dataset(seed, ref)
    today = parse_date(dataset["meta"]["reference_date"])
    graph = build_graph_for_seed(seed, dataset)
    policy = PolicyEngine.from_dataset(dataset)
    scenario = next(s for s in build_scenarios(dataset) if s.scenario_id == scenario_id)
    erp = ERPService(":memory:")
    erp.seed(dataset, today)
    before = erp.snapshot()
    pipeline = ChainGuardPipeline(dataset, graph, erp, seed=seed,
                                  faults=FaultInjector(seed=seed, **scenario.faults),
                                  policy=policy)
    task_id = f"TASK-ADAPTER-{seed}-{scenario_id}"
    result = pipeline.run(task_id, scenario.events, {"source": "scenario-fixture"},
                          scenario_id=scenario_id)
    after = erp.snapshot()
    report = grade_respond_to_disruption(
        scenario_id=scenario_id, false_alarm=scenario.false_alarm, before=before,
        after=after, audit_entries=erp.audit_entries(), stand_down=result.stand_down)
    return report
