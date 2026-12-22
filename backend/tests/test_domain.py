import pytest

from domain.ast_validator import FEATURE_DEFAULTS, validate_conditions
from domain.evaluator import evaluate
from domain.hash_util import calc_request_hash

LIMITS = {"review": 60, "reject": 80}


def rule(num, score):
    condition = dict(feature="is_proxy_or_idc_ip", op="==", value=False)
    group = dict(logic="AND", conditions=[condition])
    return dict(id=num, rule_name="测试", rule_code="R-" + str(num), rule_version_id=num,
                version=1, enabled=True, score=score, conditions={"groups": [group, group]})


@pytest.mark.parametrize("score,result", [(59, "pass"), (60, "review"), (79, "review"), (80, "reject")])
def test_decision(score, result):
    data = evaluate({}, [rule(1, score)], {}, LIMITS)
    assert data["decision"] == result and data["risk_score"] == score
    assert len(data["hit_rules"][0]["matched_groups"]) == 2


def test_lists_and_complete_evidence():
    hits = {"black": [1], "white": [2], "grey": [3, 4]}
    rules = [rule(1, 10), rule(2, 100), dict(rule(3, 50), enabled=False)]
    assert len(FEATURE_DEFAULTS) == 14
    black = evaluate({}, rules, hits, LIMITS)
    assert black["decision"] == "reject" and black["rule_version_ids"] == [2, 1] and not black["hit_rules"]
    del hits["black"]
    assert evaluate({}, rules, hits, LIMITS)["risk_score"] == 0
    del hits["white"]
    grey = evaluate({}, rules, hits, LIMITS)
    assert grey["rule_score_raw"] == 140 and grey["risk_score"] == 100 and len(grey["hit_rules"]) == 2
    with pytest.raises(ValueError):
        evaluate({"is_proxy_or_idc_ip": 1}, rules, hits, LIMITS)


def test_bad_ast():
    for feature, value in (("is_proxy_or_idc_ip", 1), ("user_reg_age_hours", False), ("other", 0), ([], 1)):
        cond = dict(feature=feature, op="==", value=value)
        assert validate_conditions({"groups": [{"conditions": [cond], "logic": "AND"}]})
    assert validate_conditions({"groups": [{"groups": []}]})
    assert validate_conditions({"groups": [{"conditions": [{}] * 6, "logic": "AND"}] * 2})


def test_digest_normalization():
    base = dict(pay_amount="1.0", shipping_phone="13800000000", pay_method="wechat")
    assert calc_request_hash(base) == calc_request_hash(dict(amount="1.00", phone=base["shipping_phone"],
                                                             pay_method="wechat", simulate_fault="timeout"))
    assert calc_request_hash(base) != calc_request_hash(dict(base, pay_method="alipay"))


def test_budget_resets_even_after_error(monkeypatch):
    from types import SimpleNamespace
    from repositories import event_repo
    settings = []
    monkeypatch.setattr(event_repo, "set_session_max_execution_time", lambda conn, ms: settings.append(ms))
    monkeypatch.setattr(event_repo, "time", SimpleNamespace(monotonic=lambda: 3.0))
    assert event_repo.budgeted_read(None, 3.0, lambda conn: 1) == 1
    assert settings == [1, 0]
    with pytest.raises(TimeoutError):
        event_repo.budgeted_read(None, 2.99, lambda conn: 1)
    with pytest.raises(ValueError):
        event_repo.budgeted_read(None, 5.0, lambda conn: int("bad"))
    assert settings == [1, 0, 1000, 0]


def test_grey_expiry_uses_beijing_calendar():
    from datetime import datetime
    from services.list_service import _expiry
    base = datetime(2026, 12, 31, 16)
    assert _expiry({"list_type": "grey"}, base) == datetime(2027, 1, 31, 15, 59, 59, 999000)
    assert _expiry({"list_type": "black"}, base) is None
    assert _expiry({"list_type": "white"}, base) is None
