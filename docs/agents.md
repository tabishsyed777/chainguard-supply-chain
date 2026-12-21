# Agents, orchestration and failure injection

The pipeline is a LangGraph `StateGraph` in
`src/chainguard/agents/orchestrator.py`:

```
START → signal ─┬─ stand_down ───────────────────────────────► END
                └─ impact ─┬─ stand_down ────────────────────► END
                           └─ options ─┬─ stand_down ────────► END
                                       └─ negotiate → execute → END
```

State is a `TypedDict` (`PipelineState`) carrying structured dicts between
nodes. Every node output is validated by Pydantic models in
`src/chainguard/agents/schemas.py`.

## Signal agent (`signal.py`)

Input: normalized news events (`title`, `summary`, `source`, `url`, `feed`).

1. **Classification** by priority cascade: `port_strike` → `weather` →
   `sanctions` → `supplier_incident` → `congestion` → `other`. Priority avoids a
   typhoon story being labelled "congestion" just because it mentions terminals.
2. **Location extraction** with a gazetteer built from the dataset's real port
   names/UN/LOCODEs and country names/ISO codes. Upper-case codes are matched
   case-sensitively so `IN` does not match the word "in". Port hits also add the
   port's country.
3. **Deduplication** by URL and by title similarity.
4. **Clustering** of the same story across sources (same port, or same type +
   country, or very similar text).
5. **Severity**: type base + high/low modifiers (major, halt, minor, resolved…),
   scaled by source credibility (Reuters/AP/official ≈ 0.9; gCaptain ≈ 0.76;
   aggregator ≈ 0.6; blog ≈ 0.38).
6. **Conflict resolution**: within a cluster, severity spread > 0.22 or a
   credible "resolved/denied" report sets `conflicting`; severity is
   credibility-weighted, and credible resolution reports cap it.
7. **Output**: `SignalAssessment` (event_type, severity, credibility,
   confidence, ports, countries, clusters, conflicting, stand_down, rationale).
   Stand-down when severity < 0.25, no location matched, or a credible report
   says resolved.

## Impact agent (`impact.py`)

Uses the graph for entity selection and a day-by-day simulation for economics:

- affected orders = open orders through affected ports (origin or gateway) ∪
  orders from suppliers in affected countries;
- delay = `severity × 14 days × (0.6 + 0.8 × port congestion)`, with a sanctions
  floor and a small slack penalty;
- for every exposed plant/part pair: start from on-hand, add inbound orders on
  their projected arrival days, subtract daily usage; first day below safety
  stock is a stock-out;
- days at risk are **incremental** over a no-event baseline simulation;
- revenue at risk = plant daily revenue × incremental days, deduplicated at
  plant level.

Stale inventory records (older than 14 days) are flagged, refreshed from the
ERP when available, otherwise haircut by 15%; both paths are recorded in
`data_quality`.

## Options agent (`options.py`)

Candidates per affected order:

| Kind | Cost | Residual delay | Risk |
|---|---|---|---|
| `do_nothing` | 0 | full impact delay | 0.55 |
| `expedite` | 3.5% of PO value + $1,500 | delay − 8d | 0.12 |
| `reroute` | $1,800 + $400 | delay − 4d | 0.18 |
| `alt_supplier` | qty × alternate price − original value + $2,500 | alternate lead time | 1 − reliability |
| `reallocate` | $350 + $2.50/unit | 2d | 0.08 |

A PuLP model (HiGHS) selects at most one option per order, under a $220k budget,
a risk cap and (for the service objective) a service floor. A reallocation
source can only be drained once. Heuristic seeds (min-cost, min-delay, min-risk,
greedy) are added to the MILP solutions, deduplicated, and filtered to a Pareto
front over (cost, lateness, risk). The executing portfolio is the best service
within budget, then lowest risk.

Policy feasibility is part of the model: the orchestrator passes an
`authorize` predicate, so the autonomous agent only selects actions it is
allowed to execute. Over-limit options remain available to the approval
workflow.

## Negotiator agent (`negotiator.py`)

Simulated supplier personalities:

| Personality | Opening ask | Walk-away | Concession |
|---|---:|---:|---|
| rigid | 1.18× list | 1.15× list | slow |
| flexible | 1.06× list | 1.00× list | fast |
| opportunistic | 1.25× list | 1.05× list | medium; raises ask if the buyer concedes fast |

- Buyer opens at 0.92× list and concedes toward the reservation price
  (1.12× list).
- Maximum six rounds (`MAX_NEGOTIATION_ROUNDS`).
- At most three shortlisted alternate-supplier negotiations per task: those in
  the executing portfolio plus the cheapest alternates from other suppliers.
- If the supplier goes silent (`FaultInjector.unresponsive_supplier`), two
  missed rounds abort the negotiation with `timeout=True`.
- Savings are measured against the supplier's **opening ask**:
  `(opening_ask − final_price) / opening_ask`.
- With `OPENAI_API_KEY` set, an OpenAI-compatible model writes each turn's
  dialogue (`llm.py`); the deterministic model still owns prices, bounds and
  round count. Without a key, the deterministic simulator writes the dialogue.

## Policy engine (`policy.py`)

Plain-Python rules, evaluated in order (mirrored in `policy/chainguard.rego`):

1. empty justification → **DENY**
2. sanctioned country (`RU, IR, KP, SY, CU`) → **DENY**
3. restricted country (`VE, MM, BY`) → **ESCALATE**
4. unapproved vendor → **DENY**
5. amount above role limit (`recovery_agent` $75k) → **ESCALATE**
6. amount above $75k escalation threshold → **ESCALATE**
7. otherwise **ALLOW**

## Executor agent (`executor.py`)

For each selected option: evaluate policy, then

- **ALLOW** → mutate the ERP/TMS (`create_purchase_order`, `expedite_order`,
  `reroute_shipment`, `transfer_inventory`, `update_order_status`);
- **ESCALATE** → create an approval request (no order mutation);
- **DENY** → write a `policy_denied` audit entry, no mutation.

Every mutation writes exactly one audit entry containing task id, actor,
action, payload, policy decision and a written justification.

## Mock ERP/TMS and audit log (`erp/`)

SQLite state (orders, shipments, inventory, approvals) exposed by FastAPI.
The audit log is append-only: SQLite triggers reject `UPDATE`/`DELETE`, and
each entry's SHA-256 hash covers the previous hash plus the canonical JSON of
the entry, so any tampering breaks verification.

## Failure injection

| Fault | Implementation | Scenario |
|---|---|---|
| Conflicting news | Contradictory events in the bundle; signal clusters and flags conflict | SCN-01, SCN-18 |
| Supplier stops responding | `FaultInjector.unresponsive_supplier`; negotiator aborts after 2 silent rounds | SCN-05 |
| Stale inventory | Old `last_updated` record; impact detects, refreshes from ERP, records note | SCN-07 (record always present) |
| Tool timeout | `FaultInjector.tool_timeout`; orchestrator catches, falls back to cached events, audits `tool_timeout_fallback` | SCN-10 |
