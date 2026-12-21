# Evaluation

`make eval` runs **20 scenarios × 3 seeds** and prints the agent's results
against two baselines. The full report is written to `data/eval/report.json`
and `data/eval/report.md`.

## Scenarios

14 real disruptions and 6 false alarms. Scenario news fixtures are synthetic
(clearly labelled); the ports and countries they name are real. Ports are
chosen from the dataset's order book at runtime, so the same scenario list
works for every seed.

| ID | Scenario | Kind | False alarm | Injected fault |
|---|---|---|---|---|
| SCN-01 | Shanghai dockworkers strike | port_strike | no | conflicting news |
| SCN-02 | Typhoon closes Busan | weather | no | |
| SCN-03 | Rotterdam congestion cascade | congestion | no | |
| SCN-04 | China export-control tightening | sanctions | no | |
| SCN-05 | Supplier factory fire in Vietnam | supplier_incident | no | unresponsive supplier |
| SCN-06 | Los Angeles port strike | port_strike | no | |
| SCN-07 | Savannah labor slowdown | port_strike | no | stale inventory |
| SCN-08 | Cyclone at Chennai | weather | no | |
| SCN-09 | Mexican supplier insolvency | supplier_incident | no | |
| SCN-10 | Jebel Ali congestion | congestion | no | tool timeout |
| SCN-11 | Hamburg port strike | port_strike | no | |
| SCN-12 | Earthquake near Tokyo | weather | no | |
| SCN-13 | Santos port closure | congestion | no | |
| SCN-14 | Ambarli congestion | congestion | no | |
| SCN-15 | Minor dredging delay (quiet port) | false_alarm_low | **yes** | |
| SCN-16 | Airline strike (unrelated sector) | false_alarm_unrelated | **yes** | |
| SCN-17 | Old strike report republished | false_alarm_resolved | **yes** | |
| SCN-18 | Conflicting reports, credible denial | false_alarm_conflicting | **yes** | |
| SCN-19 | Sanctions rumor, no supplier exposure | false_alarm_no_exposure | **yes** | |
| SCN-20 | Duplicate low-severity report | false_alarm_duplicate | **yes** | |

## Metrics

**False-alarm handling.** A run counts as correct when
`predicted_false_alarm == scenario.false_alarm`, where predicted means the agent
stood down or found no affected orders.

**Impact accuracy vs computed truth.** `eval/truth.py` independently selects
affected orders from the raw dataset and simulates stock-outs with its own day
loop. It does not import the impact agent. Score:

```
accuracy = 0.60 × order-Jaccard
         + 0.25 × max(0, 1 − stock-out MAE / 15 days)
         + 0.15 × max(0, 1 − |predicted − truth revenue| / truth revenue)
```

Truth uses the scenario's intended port/country and a fixed hazard severity per
event type (0.80 for strikes/weather/sanctions, 0.70 supplier incidents, 0.55
congestion). The agent uses its own signal severity, so severity errors count.

**Total cost.** One shared model for the agent and both baselines:

```
total cost = action spend
           + $4,000 × late days per affected order
           + 35% × plant daily revenue × incremental stock-out days
```

The stock-out term is relative to a no-event baseline, so ordinary
business-as-usual shortages do not inflate every strategy equally.

**Service level.** Share of affected orders whose projected arrival is on or
before the due date.

**Policy violations.** Every executed agent action is re-evaluated by the policy
engine; a non-ALLOW decision counts as a violation. Target: zero.

**Negotiation savings.** Mean of `(opening ask − final price) / opening ask`
across agreed negotiations, plus the dollar total.

## Baselines

| Baseline | Behaviour |
|---|---|
| **Always expedite** | Expedite every affected order, ignoring budget, vendor approvals and negotiation |
| **Rule-based** | Severity ≥ 0.7 → expedite; otherwise reroute to the nearest US port; no alternate sourcing, reallocation or negotiation |

Both baselines use the same truth-affected orders and the same cost model.
Their actions are also checked against policy, which is why they show vendor
violations (they do not respect the approved-vendor list).

## Results (seeds 7, 11, 23)

| Metric | ChainGuard | Always expedite | Rule-based |
|---|---:|---:|---:|
| Total cost | **$9,879,272** | $12,480,871 | $12,928,631 |
| Agent vs baseline | — | **−22.2%** | **−25.1%** |
| Service level | **80.7%** | 77.1% | 75.7% |
| Policy violations | **0** | 40 per seed (vendors) | 40 per seed (vendors) |

- False-alarm handling: **100%**
- Impact accuracy: **98.1%** (Jaccard 100%, stock-out MAE 0.9 days)
- Negotiation savings: **6.5%** ($125,641 across 71 deals)
- POs created: **215**; audit chain valid on all seeds

Per seed:

| Seed | Agent | Always expedite | Rule-based | Service | Impact acc. | False alarms |
|---|---:|---:|---:|---:|---:|---:|
| 7 | $2,829,220 | $3,902,358 | $3,981,564 | 81.9% | 100.0% | 100% |
| 11 | $4,806,534 | $4,587,545 | $4,887,800 | 77.4% | 100.0% | 100% |
| 23 | $2,243,517 | $3,990,967 | $4,059,268 | 82.9% | 94.3% | 100% |

## Caveats

- On seed 11 the agent is slightly more expensive than always-expedite while
  achieving a better service level; the aggregate win is driven by seeds 7 and
  23. This is reported as-is.
- The truth computation is independently coded but shares the same high-level
  delay assumption; it validates graph selection and the inventory arithmetic,
  not the underlying logistics model.
- Scenario news is synthetic. Live-event behaviour is exercised by
  `make demo-live` and the signal unit tests.
- Costs are model outputs, not real market prices.
