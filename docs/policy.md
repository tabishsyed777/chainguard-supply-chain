# Policy engine

The authoritative implementation is `src/chainguard/agents/policy.py` (plain
Python). `policy/chainguard.rego` mirrors it for deployments that run OPA.

## Request

```python
PolicyRequest(
    action_type="create_po",   # create_po | expedite | reroute | reallocate
    amount=91_000,             # committed USD for this action
    vendor_id="SUP-001",
    country="CN",
    role="recovery_agent",
    justification="Recovery alt_supplier for PO-10042 ...",
    po_id="PO-10042",
)
```

## Rules (first match wins)

| # | Rule id | Condition | Decision |
|---|---|---|---|
| 1 | `JUSTIFICATION_REQUIRED` | justification is blank | **DENY** |
| 2 | `SANCTIONS_COUNTRY` | country ∈ `{RU, IR, KP, SY, CU}` | **DENY** |
| 3 | `RESTRICTED_COUNTRY` | country ∈ `{VE, MM, BY}` | **ESCALATE** |
| 4 | `VENDOR_NOT_APPROVED` | vendor not on the approved list | **DENY** |
| 5 | `ROLE_SPEND_LIMIT` | amount > role limit | **ESCALATE** |
| 6 | `ESCALATION_THRESHOLD` | amount > $75,000 | **ESCALATE** |
| 7 | `WITHIN_LIMITS` | otherwise | **ALLOW** |

Role limits (per action):

| Role | Limit |
|---|---:|
| `planner` | $50,000 |
| `recovery_agent` | $75,000 |
| `ops_manager` | $250,000 |
| `director` | $2,000,000 |

The sanctions and restricted lists are **illustrative**, not a live OFAC feed,
and are not legal advice.

## Decisions and the executor

- **ALLOW** → the executor mutates the ERP/TMS and the audit entry records the
  policy decision.
- **ESCALATE** → an approval request is created (`APR-xxxx`) and no order is
  mutated. A human can approve or reject it through the dashboard/API. If
  approved, the action can proceed under a `HUMAN_APPROVAL` policy decision.
- **DENY** → a `policy_denied` audit entry is written and nothing changes.

## Examples

| Request | Decision |
|---|---|
| $10k alternate PO from approved `SUP-004` (DE) | ALLOW |
| $91k expedite as `recovery_agent` | ESCALATE (`ROLE_SPEND_LIMIT`) |
| $10k PO from approved supplier in `RU` | DENY (`SANCTIONS_COUNTRY`) |
| $10k PO from `SUP-999` (not approved) | DENY (`VENDOR_NOT_APPROVED`) |
| $400k PO as `director`, vendor approved, country `CN` | ESCALATE (`ESCALATION_THRESHOLD`) |
| Any action with an empty justification | DENY (`JUSTIFICATION_REQUIRED`) |

## Rego mirror

`policy/chainguard.rego` exposes `decision`, `rule_id` and
`requires_approval` for input shaped like the request above. The Python engine
is what the system runs; the Rego file is provided for OPA-based deployments.
