"""Policy engine test vectors (14.8, 14.9, 17.15.9)."""

import pytest
from omnibrain.policy.engine import PolicyContext, PolicyEngine


def ev(tool, ac, spec="growth", args=None, **kw):
    return PolicyEngine().evaluate(PolicyContext(tool, ac, args or {}, spec, "t", "c", **kw))


@pytest.mark.parametrize("ac", ["C0", "C1", "C2"])
def test_low_classes_autonomous(ac):
    assert ev("x", ac).decision == "allow"


@pytest.mark.parametrize("ac", ["C3", "C4", "C6", "C7", "C8"])
def test_c3_plus_require_approval_or_deny_by_default(ac):
    assert ev("x", ac, spec="engineering" if ac in ("C7", "C8") else "operations").decision in ("require_approval", "deny")


def test_c5_payments_denied_in_v1():
    d = ev("payments.initiate", "C5", spec="finance", args={"amount_inr": 100})
    assert d.decision == "deny"


def test_permission_matrix_forbidden_and_draft_only():
    assert ev("email.send", "C3", spec="research").decision == "deny"  # N
    assert ev("email.send", "C3", spec="strategy").decision == "deny"  # D (draft only)
    assert ev("email.send", "C3", spec="revenue").decision == "require_approval"  # A
    assert ev("knowledge.search", "C1", spec="critic").decision == "deny"  # critic is read-only


def test_ads_budget_rule_relaxes_within_limits_and_requires_approval_above():
    company = {"monthly_ads_spent_inr": 100000, "monthly_ads_cap_inr": 300000}
    ok = ev("ads.update_budget", "C4", args={"delta_pct": 15, "new_daily_budget_inr": 8000, "projected_inr": 50000}, company=company)
    assert ok.decision == "allow" and "ads-budget-increase" in ok.rule_ids
    big = ev("ads.update_budget", "C4", args={"delta_pct": 40, "new_daily_budget_inr": 8000, "projected_inr": 50000}, company=company)
    assert big.decision == "require_approval"
    unknown = ev("ads.update_budget", "C4", args={"delta_pct": 10}, company={})
    assert unknown.decision == "require_approval"  # fail closed on missing inputs


def test_untrusted_influence_never_relaxed_by_template_rule():
    company = {"preapproved_templates": ["t1"]}
    d = ev("email.send", "C3", spec="revenue", args={"template_id": "t1", "recipients_count": 2}, company=company, channel="email",
           task={"influenced_by_untrusted_content": True})
    assert d.decision == "require_approval"
    d2 = ev("email.send", "C3", spec="revenue", args={"template_id": "t1", "recipients_count": 2}, company=company, channel="email",
            task={"influenced_by_untrusted_content": False})
    assert d2.decision == "allow"  # pre-approved template, few recipients (14.9.1)


def test_kill_switch_disabled_tool_and_daily_limit():
    assert ev("x", "C1", kill_switch_active=True).decision == "deny"
    assert ev("x", "C0", kill_switch_active=True).decision == "allow"
    assert ev("x", "C0", kill_switch_active=True, task={"origin": "scheduled"}).decision == "deny"
    assert ev("x", "C0", tool_enabled=False).decision == "deny"
    assert ev("x", "C2", writes_today=200).decision == "deny"


def test_task_autonomy_ceiling_and_anomaly_guard():
    assert ev("x", "C2", task={"autonomy_max": "C1"}).decision == "require_approval"
    d = ev("x", "C2", task={"origin": "scheduled"}, usual_volume=10, planned_volume=40)
    assert d.decision == "require_approval" and "anomaly-guard" in d.rule_ids


def test_feature_flag_ceiling_blocks_c7_c8_in_v1():
    d = ev("data.delete", "C8", spec="engineering", args={"scope_confirmation": "delete artifact x"})
    assert d.decision == "deny" and "feature-flag-ceiling" in d.rule_ids


def test_required_fields_for_destructive_and_production(monkeypatch):
    from omnibrain.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_enabled_action_class", "C8")
    assert ev("data.delete", "C8", spec="engineering", args={}).decision == "deny"
    assert ev("data.delete", "C8", spec="engineering", args={"scope_confirmation": "delete artifact x"}).decision == "require_approval"
    assert ev("deploy.production", "C7", spec="engineering", args={}).decision == "deny"


def test_cross_company_action_requires_approval():
    d = ev("x", "C2", args={"company_id": "other"}, task={"company_id": "c"})
    assert d.decision == "require_approval"
