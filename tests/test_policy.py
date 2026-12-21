from chainguard.agents.policy import PolicyEngine, PolicyRequest


def _engine():
    return PolicyEngine(approved_vendors={"SUP-001", "SUP-002"},
                        supplier_countries={"SUP-001": "CN", "SUP-002": "DE"})


def _req(**kwargs):
    base = dict(action_type="create_po", amount=1000, vendor_id="SUP-001",
                country="CN", role="recovery_agent", justification="recovery for strike")
    base.update(kwargs)
    return PolicyRequest(**base)


def test_allow_within_limits():
    d = _engine().evaluate(_req())
    assert d.decision == "ALLOW" and d.rule_id == "WITHIN_LIMITS"


def test_role_spend_limit_escalates():
    d = _engine().evaluate(_req(amount=90_000))
    assert d.decision == "ESCALATE"
    assert d.rule_id == "ROLE_SPEND_LIMIT"
    assert d.requires_approval


def test_sanctions_deny():
    d = _engine().evaluate(_req(country="RU", amount=100))
    assert d.decision == "DENY" and d.rule_id == "SANCTIONS_COUNTRY"


def test_restricted_country_escalates():
    d = _engine().evaluate(_req(country="VE", amount=100))
    assert d.decision == "ESCALATE" and d.rule_id == "RESTRICTED_COUNTRY"


def test_unapproved_vendor_denied():
    d = _engine().evaluate(_req(vendor_id="SUP-999"))
    assert d.decision == "DENY" and d.rule_id == "VENDOR_NOT_APPROVED"


def test_justification_required():
    d = _engine().evaluate(_req(justification="  "))
    assert d.decision == "DENY" and d.rule_id == "JUSTIFICATION_REQUIRED"


def test_escalation_threshold_for_higher_role():
    d = _engine().evaluate(_req(role="ops_manager", amount=100_000))
    assert d.decision == "ESCALATE" and d.rule_id == "ESCALATION_THRESHOLD"


def test_dataset_engine_marks_approved_vendors(dataset):
    engine = PolicyEngine.from_dataset(dataset)
    approved = [s["supplier_id"] for s in dataset["suppliers"] if s["approved_vendor"]]
    assert engine.approved_vendors == set(approved)
