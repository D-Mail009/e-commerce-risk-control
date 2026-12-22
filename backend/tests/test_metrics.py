"""只用手算样本和非独立集验证评估流程，不触发独立集求值。"""
from copy import deepcopy

import pytest

from domain.ast_validator import FEATURE_DEFAULTS
from scripts import eval_metrics as metrics
from scripts.freeze_samples import generate


def test_hand_counted_scores_and_isolation():
    def sample(label, event="login", hit=None):
        return dict(label=label, features=FEATURE_DEFAULTS.copy(), event_type=event,
                    list_hits={hit: [1]} if hit else {})
    rows = [sample("fraud"), sample("normal"), sample("fraud", "order_create"),
            sample("normal", hit="white"), sample("fraud", hit="black")]
    condition = dict(feature="user_reg_age_hours", op="<", value=10)
    rule = dict(id=1, rule_version_id=1, rule_code="ONE", version=1, rule_name="测试",
                score=80, enabled=True, event_type="login",
                conditions=dict(groups=[dict(logic="AND", conditions=[condition])]))
    rules = [rule, dict(rule, id=2, event_type="all", enabled=False, score=100)]
    original = deepcopy((rows, rules))
    group = metrics.classify(rows, rules, 60, 80)
    assert [group[k] for k in ("TP", "FP", "TN", "FN", "review_count")] == [2, 1, 1, 1, 0]
    assert [group[k] for k in metrics.METRICS] == pytest.approx([200/3, 50, 60, 200/3, 200/3, 200/3, 0])
    other = metrics.classify(rows, rules, 60, 90)
    assert other["人工审核占比"] == 40 and other["FN"] == 2 and other["精确率"] == 100
    assert metrics.classify(rows[:1], [], 60, 80)["精确率"] is None
    assert (rows, rules) == original


def test_snapshots_read_only(tmp_path):
    from scripts.freeze_samples import freeze
    seen = set()
    for name in ("debug", "demo"):
        split = metrics.load_split(metrics.DATA, name, seen)
        assert split == generate(name)
    with pytest.raises(FileExistsError):
        freeze(tmp_path)
    (tmp_path/"manifest.json").write_bytes((metrics.DATA/"manifest.json").read_bytes())
    (tmp_path/"demo.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="校验失败"):
        metrics.load_split(tmp_path, "demo", set())


def test_operational_denominators():
    expected = [dict(request_id="A", action_type="rule_change"), dict(request_id="B", action_type="archive")]
    case = dict(source="system_review", status="archived", created_at="2026-12-21 00:00:00")
    data = dict(week_start="2026-12-21", expected=expected, audits=[expected[0], expected[0]],
                cases=[case, dict(case, status="reviewing"), dict(case, source="system_auto_reject"),
                       dict(case, created_at="2026-12-20 23:59:59"), dict(case, created_at="2026-12-28 00:00:00")])
    assert metrics.operations(data) == {"周案件闭环处置率": [1, 2], "规则变更可追溯率": [0, 1], "审计留痕完整性": [1, 2]}
    assert "未提供运营资料" in metrics.markdown(dict(results={}, operations=metrics.operations(None)))
    assert "分母为零" in metrics.fmt(metrics.percent(0, 0))


def test_single_use_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(metrics, "REPORT", tmp_path)
    monkeypatch.setattr(metrics.sys, "argv", ["eval_metrics.py", "--final"])
    with pytest.raises(SystemExit) as error:
        metrics.main()
    assert error.value.code == 2
