"""F-34 离线验证。默认只处理调试集与演示集，--final 会封存独立集验证结果。"""
import argparse
import json
import math
import sys
from collections import Counter
from contextlib import nullcontext
from datetime import date, timedelta
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
from core import config
from core.database import query_all
from domain.ast_validator import FEATURE_TYPES, validate_conditions
from domain.enums import EVENT_TYPES, VERIFY_METHODS
from domain.evaluator import evaluate
from repositories.rule_repo import get_thresholds
from scripts.freeze_samples import SETS, VERSION, digest

DISCLAIMER = "结论限定于模拟数据环境，不代表真实电商业务的风控能力。"
DATA = ROOT/"datasets"/VERSION
REPORT = ROOT/"reports"/("final-"+VERSION)
NAMES = {"debug": "规则调试集", "independent": "独立测试集", "demo": "答辩演示集"}
METRICS = ("拦截率", "误杀率", "准确率", "精确率", "召回率", "F1", "人工审核占比")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_split(folder, name, seen):
    data = read_json(folder/(name+".json"))
    if digest(data) != read_json(folder/"manifest.json")[name]:
        raise ValueError("冻结快照校验失败 " + name)
    rows = data["samples"]
    if (data["version"] != VERSION or data["split"] != name or len(rows) != SETS[name][0]
            or Counter(r["label"] for r in rows) != {"fraud": len(rows)//2, "normal": len(rows)//2}):
        raise ValueError("版本、数量或标签不符")
    for row in rows:
        key, f, hits = row["sample_id"], row["features"], row["list_hits"]
        if key in seen or row["event_type"] not in EVENT_TYPES or f.keys() != FEATURE_TYPES.keys():
            raise ValueError("重复样本、事件类型或特征有误 " + key)
        seen.add(key)
        for k, value in f.items():
            if not (type(value) is bool if FEATURE_TYPES[k] == "bool" else
                    type(value) in (int, float) and math.isfinite(value)):
                raise ValueError("特征类型错误 " + k)
        if set(hits) != {"black", "white", "grey"} or not all(isinstance(v, list) for v in hits.values()):
            raise ValueError("名单命中格式错误")
    return data


def snapshot(settings):
    with pymysql.connect(host=settings["DB_HOST"], port=settings["DB_PORT"], user=settings["DB_USER"],
                         password=settings["DB_PASSWORD"], database=settings["DB_NAME"], charset="utf8mb4",
                         cursorclass=pymysql.cursors.DictCursor) as conn:
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        limits = get_thresholds(conn)
        rules = query_all(conn, """SELECT r.id,r.rule_code,r.rule_name,r.event_type,r.conditions_json,
           r.score,r.enabled,r.version,v.id AS rule_version_id FROM risk_rule r LEFT JOIN rule_version v
           ON v.rule_id=r.id AND v.version=r.version WHERE r.enabled=1 ORDER BY r.score DESC,r.id""")
        conn.rollback()
    if limits["review_threshold"] != 60:
        raise ValueError("本实验要求人审阈值 60，未修改当前配置")
    for r in rules:
        r["conditions"] = json.loads(r.pop("conditions_json"))
        if not r["rule_version_id"] or validate_conditions(r["conditions"]):
            raise ValueError("无有效版本或条件非法 " + r["rule_code"])
    return dict(rules=rules, review=limits["review_threshold"], configured_reject=limits["reject_threshold"],
                threshold_version=limits["version"])


def percent(n, total):
    return 100*n/total if total else None


def classify(rows, rules, review, reject):
    applicable = {kind: sorted((r for r in rules if r["enabled"] and r["event_type"] in ("all", kind)),
                               key=lambda r: (-r["score"], r["id"])) for kind in EVENT_TYPES}
    tp = fp = tn = fn = reviews = 0
    for row in rows:
        decision = evaluate(row["features"], applicable[row["event_type"]], row["list_hits"],
                            dict(review=review, reject=reject))["decision"]
        positive = decision == "reject"
        reviews += decision == "review"
        if row["label"] == "fraud":
            tp += positive
            fn += not positive
        else:
            fp += positive
            tn += not positive
    recall = percent(tp, tp+fn)
    values = (recall, percent(fp, fp+tn), percent(tp+tn, len(rows)), percent(tp, tp+fp),
              recall, percent(2*tp, 2*tp+fp+fn), percent(reviews, len(rows)))
    return dict(reject=reject, TP=tp, FP=fp, TN=tn, FN=fn, review_count=reviews,
                **dict(zip(METRICS, values, strict=True)))


def operations(data):
    if data is None:
        return {}
    start = date.fromisoformat(data["week_start"])
    cases = [c for c in data["cases"] if c["source"] == "system_review"
             and start <= date.fromisoformat(c["created_at"][:10]) < start + timedelta(days=7)]
    def keys(rows):
        return Counter((r["request_id"], r["action_type"]) for r in rows)
    expected = keys(data["expected"])
    matches = expected & keys(data["audits"])
    changes = [r for r in data["audits"] if r["action_type"] == "rule_change"]
    def complete(r):
        after = r.get("after") or {}
        return (bool(after.get("change_reason", "").strip()) and after.get("verify_method") in VERIFY_METHODS
                and (bool(r.get("before")) or after.get("change_type") == "create")
                and "conditions" in after and "score" in after)
    valid = keys(r for r in changes if complete(r)) & expected
    return {"周案件闭环处置率": [sum(c["status"] in ("resolved", "archived") for c in cases), len(cases)],
            "规则变更可追溯率": [valid.total(), sum(v for (_, a), v in expected.items() if a == "rule_change")],
            "审计留痕完整性": [matches.total(), expected.total()]}


def fmt(value):
    return "不可计算（分母为零）" if value is None else f"{value:.2f}%"


def markdown(report):
    lines = ["# 风控效果验证", "", DISCLAIMER, "",
             "按预标注场景区分作弊和正常。仅拦截计正类，人审与放行均计负类。人审阈值固定为 60，默认拦截阈值为 80。", "",
             "| 数据集 | 阈值 | TP | FP | TN | FN | 人审数 | " + " | ".join(METRICS) + " |",
             "|" + "---|"*14]
    for name, groups in report["results"].items():
        for g in groups:
            row = [NAMES[name]] + [str(g[k]) for k in ("reject", "TP", "FP", "TN", "FN", "review_count")]
            lines.append("| " + " | ".join(row + [fmt(g[k]) for k in METRICS]) + " |")
    if "independent" in report["results"]:
        default = next(g for g in report["results"]["independent"] if g["reject"] == 80)
        lines.extend(["", "## 独立测试集默认组", ""])
        for key, target, passed in (("拦截率", "≥ 90%", default["拦截率"] >= 90),
                                    ("误杀率", "≤ 5%", default["误杀率"] <= 5)):
            lines.append(f"- {key} {fmt(default[key])}，目标 {target}，" + ("达标" if passed else "未达标"))
    lines.extend(["", "## 独立运营核对", "",
                  "仅统计隔离功能验收批次。案件限定于该周新增人审案件，操作与审计按请求标识和动作类型匹配。", ""])
    for key in ("周案件闭环处置率", "规则变更可追溯率", "审计留痕完整性"):
        if key in report["operations"]:
            n, total = report["operations"][key]
            lines.append(f"- {key} {fmt(percent(n, total))}（{n}/{total}）")
        else:
            lines.append(f"- {key} 不可计算（未提供运营资料）")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", action="store_true", help="仅从独立临时库读取定稿种子策略")
    parser.add_argument("--final", action="store_true", help="一次性运行三组并封存结果")
    parser.add_argument("--operations", type=Path)
    args = parser.parse_args()
    if args.final and REPORT.exists():
        parser.error("该版本已有独立验证记录，请直接查阅 " + str(REPORT))
    seen = set()
    splits = {k: load_split(DATA, k, seen) for k in SETS if args.final or k != "independent"}
    facts = read_json(args.operations) if args.operations else None
    ops = operations(facts)
    if args.seed:
        sys.path.insert(0, str(ROOT/"backend/tests"))
        from isolated_mysql import isolated_mysql
        source = isolated_mysql()
    else:
        source = nullcontext(vars(config))
    with source as settings:
        policy = snapshot(settings)
    if args.final:
        REPORT.mkdir(parents=True, exist_ok=False)
    report = dict(disclaimer=DISCLAIMER, version=VERSION, policy=policy, operations=ops,
                  operations_digest=digest(facts) if facts else None,
                  datasets={name: digest(data) for name, data in splits.items()}, results={})
    for name, data in splits.items():
        report["results"][name] = [classify(data["samples"], policy["rules"], policy["review"], t)
                                   for t in (70, 80, 90)]
    text = markdown(report)
    if args.final:
        (REPORT/"results.json").write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
        (REPORT/"metrics.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
