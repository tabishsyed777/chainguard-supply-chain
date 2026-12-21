# ChainGuard policy, Rego mirror of src/chainguard/agents/policy.py.
# The Python engine is authoritative in this repository; this file is provided
# for deployments that run OPA. Input shape:
# {"action_type": "...", "amount": 1000, "vendor_id": "SUP-001",
#  "country": "CN", "role": "recovery_agent", "justification": "..."}
package chainguard

import future.keywords.if

default decision := "ALLOW"
default rule_id := "WITHIN_LIMITS"

sanctioned := {"RU", "IR", "KP", "SY", "CU"}
restricted := {"VE", "MM", "BY"}
limits := {"recovery_agent": 75000, "planner": 50000, "ops_manager": 250000, "director": 2000000}
escalation_threshold := 75000

decision := "DENY" if {
    not input.justification
}
rule_id := "JUSTIFICATION_REQUIRED" if {
    not input.justification
}

decision := "DENY" if {
    input.country
    sanctioned[input.country]
}
rule_id := "SANCTIONS_COUNTRY" if {
    input.country
    sanctioned[input.country]
}

decision := "ESCALATE" if {
    input.country
    restricted[input.country]
}
rule_id := "RESTRICTED_COUNTRY" if {
    input.country
    restricted[input.country]
}

decision := "DENY" if {
    input.vendor_id
    not input.approved_vendors[input.vendor_id]
}
rule_id := "VENDOR_NOT_APPROVED" if {
    input.vendor_id
    not input.approved_vendors[input.vendor_id]
}

decision := "ESCALATE" if {
    limit := limits[input.role]
    input.amount > limit
}
rule_id := "ROLE_SPEND_LIMIT" if {
    limit := limits[input.role]
    input.amount > limit
}

decision := "ESCALATE" if {
    input.amount > escalation_threshold
}
rule_id := "ESCALATION_THRESHOLD" if {
    input.amount > escalation_threshold
}

requires_approval := true if { decision == "ESCALATE" }
