# ChainGuard · Supply chain recovery

**A port disruption puts orders at risk. Which shipments should move first?** Trace affected suppliers, compare recovery costs and see which decisions need approval before the simulated ERP records them.

Start with Python 3.12 and uv. The included event and trade snapshots support a repeatable first run. Use `make demo-live` when you want to try a current event feed.

## System overview

A supply-chain disruption response system: it watches a live event feed,
measures exposure across a supplier/port/plant graph, optimises recovery
options, negotiates with simulated suppliers, enforces policy, and executes
approved actions against a mock ERP/TMS with an append-only audit log.

Grounding is split deliberately: **public trade data and live news are real**;
the company/order/inventory layer is **seeded synthetic**. Every record is
labelled `real`, `synthetic` or `derived` (run `.venv/bin/python -m chainguard.cli provenance`).

## Quick start

```bash
make setup          # venv + dependencies (uv)
make data           # synthetic layer + real UN Comtrade join + provenance manifest
make graph          # build the graph store (SQLite, recursive CTEs)
make demo           # run a scenario end-to-end, write data/demo/run.json
make demo-live      # same, but prefer a real live GDELT/RSS event
make frontend       # build the React control tower (npm)
make serve          # FastAPI + built frontend on http://localhost:8000
make eval           # 20 scenarios x 3 seeds vs both baselines
make test           # pytest (96 tests)
```

No API key is required. Optional environment variables:

| Variable | Effect |
|---|---|
| `COMTRADE_API_KEY` | Use the UN Comtrade subscription endpoint instead of the public preview |
| `OPENAI_API_KEY` (+ `OPENAI_BASE_URL`, `CHAINGUARD_LLM_MODEL`) | LLM-written negotiation dialogue; otherwise a deterministic simulator is used |
| `CHAINGUARD_TODAY` | Freeze the reference date for reproducible runs |

## Architecture

```
 GDELT / RSS news ──► Signal agent ──► Impact agent ──► Options agent ──► Negotiator
                          │                 │                │                 │
                          ▼                 ▼                ▼                 ▼
                     stand down?      affected orders   MILP + Pareto     price/qty/date
                                      stock-out dates   portfolios        bounded by
                                      revenue at risk                     reservation
                          │
                          ▼
                    Policy engine ──► Executor ──► mock ERP/TMS (FastAPI)
                    (limits, vendors,      │              + SQLite state
                     sanctions, human      └──► append-only, hash-chained audit log
                     escalation)
```

The pipeline is a LangGraph `StateGraph`
(`src/chainguard/agents/orchestrator.py`): `signal → (stand_down | impact) →
options → negotiate → execute`.

### Agents

| Agent | Responsibility |
|---|---|
| **Signal** | Classify events, extract ports/countries with a gazetteer, deduplicate, cluster conflicting reports, score severity/credibility, structured `SignalAssessment` output |
| **Impact** | Graph traversal → affected orders; day-by-day inventory simulation → stock-out dates and revenue at risk (deterministic) |
| **Options** | Generate expedite/reroute/alternate-supplier/reallocate/no-action candidates; PuLP MILP (HiGHS) over budget/risk/service; Pareto frontier over cost/delay/risk |
| **Negotiator** | Buyer vs simulated supplier (rigid / flexible / opportunistic), bounded by reservation price and max rounds; optional LLM dialogue |
| **Policy** | Role spend limits, approved-vendor list, sanctions/restricted-country checks, human escalation above threshold |
| **Executor** | Writes POs, expedites, reroutes and stock transfers to the ERP/TMS; every action (and every denial/escalation) is audited with justification |

## Data: what is real and what is synthetic

| Dataset | Label | Details |
|---|---|---|
| UN Comtrade trade flows | **REAL** | US imports (HS6, partner country, 2023) via `comtradeapi.un.org`; 230 records, cached and joined to supplier-part links |
| GDELT / RSS events | **REAL** | Live headlines from the GDELT DOC API with RSS fallback (`gcaptain`, Google News); a recorded snapshot is the offline fallback |
| Ports and coordinates | **REAL** | 25 ports with UN/LOCODE identifiers and real coordinates |
| Suppliers (20), plants (5), parts (24), BOM, inventory, 200 POs, shipments | **SYNTHETIC** | Seeded generator in `src/chainguard/data/synthetic.py`; company names are fictional, countries/ports are real |
| Congestion index, lead times, reliability, prices | **SYNTHETIC** | Seeded, deterministic per seed |
| Impact, options, policy decisions, eval metrics | **DERIVED** | Computed from the layers above |

The provenance manifest is written to `data/generated/seed-<n>/provenance.json`
and shown in the UI footer.

## Graph model

Nodes: `Supplier`, `Port`, `Part`, `Plant`, `Order` (plus `Country`).
Edges: `supplies`, `ships_via`, `requires` (plus `delivers_to`, `located_in`).

Named traversals include orders through a port (origin or US gateway),
orders from a supplier country, dependent plant/part pairs, alternate
suppliers for a part, and a recursive reachability query with cycle protection.
The implementation is SQLite with recursive CTEs; the schema and queries are
portable to Postgres, and `docs/graph.md` provides the Neo4j Cypher equivalents.

## Failure injection

| Injection | Where | Handling |
|---|---|---|
| Conflicting news reports | SCN-01 (and a false-alarm duplicate) | Clustered, credibility-weighted severity, `conflicting` flag |
| Supplier stops responding | SCN-05 | Negotiation aborts after repeated timeouts; deal marked `timeout` |
| Stale inventory record | SCN-07 (and always present in the data) | Detected by age, refreshed from the ERP, noted in `data_quality` |
| Tool timeout | SCN-10 | Event-feed timeout is caught, cached events are used, audit entry `tool_timeout_fallback` |

## Evaluation (3 seeds × 20 scenarios)

From `make eval` (`data/eval/report.md`):

| Metric | ChainGuard | Always expedite | Rule-based |
|---|---:|---:|---:|
| Total cost | **$9,879,272** | $12,480,871 | $12,928,631 |
| Service level | **80.7%** | 77.1% | 75.7% |
| Policy violations | **0** | — | — |

- False-alarm handling: **100%** (6 false alarms per seed correctly stood down)
- Impact accuracy vs computed truth: **98.1%** (order Jaccard 100%, stock-out MAE 0.9 days)
- Negotiation savings vs opening offer: **6.5%** ($125,641 over 71 deals)
- POs created: 215 · audit chain valid on all seeds

The agent is cheaper than both baselines overall and has the best service
level. Per-seed honesty: on seed 11 always-expedite is slightly cheaper
($4.59M vs $4.81M) though it services fewer orders. See `docs/eval.md`.

## Definition of done

1. **One real news event flows through to an approved purchase order.**
   `make demo-live` fetches a real GDELT/RSS event that intersects the
   supply-chain network, runs the full pipeline and executes a policy-approved
   PO (`approved_po` in `data/demo/run.json`). If no live event currently
   intersects the network, the demo falls back to a clearly labelled scenario.
2. **`make eval` prints results against both baselines** (table above).

## Project layout

```
chainguard/
├── src/chainguard/
│   ├── data/        synthetic generator, Comtrade client, GDELT/RSS feed, provenance
│   ├── graph/       graph store + recursive traversal queries
│   ├── agents/      signal, impact, options, negotiator, policy, executor, LangGraph pipeline
│   ├── erp/         mock ERP/TMS service and hash-chained audit log
│   ├── eval/        scenarios, independent truth, cost model, baselines, runner
│   ├── adapter/     "respond_to_disruption" task registry + ERP-diff/audit grader
│   ├── api/         FastAPI dashboard + ERP/TMS endpoints
│   ├── demo.py      end-to-end demo payload for the UI
│   └── cli.py       data / graph / events / demo / eval / adapter / provenance
├── frontend/        React + Leaflet + React Flow control tower
├── policy/          Rego mirror of the Python policy engine
├── docs/            graph, agents, evaluation, policy
└── tests/           96 pytest tests
```

## Honest limitations

- The ERP/TMS is a mock; no real purchase orders are placed.
- The sanctions list is illustrative, not a live OFAC feed and not legal advice.
- Trade values are a cached 2023 annual snapshot; they ground supplier-country
  context, not live pricing.
- GDELT is aggressively rate-limited; RSS is the normal fallback.
- The LLM negotiator requires an API key; without one, the deterministic
  simulator drives the same bounded protocol.
- Scenario news fixtures in the evaluation are synthetic; ports and countries
  they reference are real.
- The graph store is SQLite with recursive CTEs in this environment (no
  Postgres/Neo4j server is required). The schema and queries are portable to
  Postgres, and Cypher equivalents are in `docs/graph.md`.
