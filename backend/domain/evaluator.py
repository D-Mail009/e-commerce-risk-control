import operator

from domain.ast_validator import FEATURE_DEFAULTS, FEATURE_TYPES

_OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq}


def _match_condition(condition, features):
    name = condition["feature"]
    actual = features.get(name, FEATURE_DEFAULTS[name])
    if FEATURE_TYPES[name] == "bool" and type(actual) is not bool:
        raise ValueError("布尔特征类型错误")
    if FEATURE_TYPES[name] == "number" and type(actual) not in (float, int):
        raise ValueError("数值特征类型错误")
    op, value = condition["op"], condition["value"]
    if _OPS[op](actual, value):
        return dict(feature=name, actual_value=actual, op=op, compare_value=value)


def _match_group(group, features, index):
    evidence = [_match_condition(cond, features) for cond in group["conditions"]]
    if evidence and all(evidence):
        return dict(group_no=index, conditions=evidence)


def _score_to_level_decision(score, thresholds):
    if score >= thresholds["reject"]:
        return "reject", "high"
    if score >= thresholds["review"]:
        return "review", "medium"
    return "pass", "low"


def _short_circuit(decision, risk_level, risk_score, list_hits, which, rule_version_ids, thresholds):
    return dict(decision=decision, risk_level=risk_level, risk_score=risk_score, rule_score_raw=0,
                list_basis=dict(list_hits, grey_score=0, short_circuit=which), hit_rules=[],
                rule_version_ids=rule_version_ids, thresholds=thresholds)


def evaluate(features: dict, rules: list[dict], list_hits: dict, thresholds: dict) -> dict:
    active = sorted((r for r in rules if r.get("enabled")), key=lambda r: (-r["score"], r["id"]))
    versions = [r["rule_version_id"] for r in active]
    basis = {name: list_hits.get(name, []) for name in ("black", "white", "grey")}
    if basis["black"]:
        return _short_circuit("reject", "high", 100, basis, "black", versions, thresholds)
    if basis["white"]:
        return _short_circuit("pass", "low", 0, basis, "white", versions, thresholds)
    raw = 30 if basis["grey"] else 0
    basis.update(grey_score=raw, short_circuit=None)
    hits = []
    for rule in active:
        groups = rule["conditions"]["groups"]
        matched = [match for i, group in enumerate(groups, 1) if (match := _match_group(group, features, i))]
        if matched:
            raw += rule["score"]
            hits.append(dict(rule_id=rule["id"], rule_code=rule["rule_code"], rule_name=rule["rule_name"],
                             version=rule["version"], rule_version_id=rule["rule_version_id"],
                             score=rule["score"], matched_groups=matched))
    score = min(100, raw)
    decision, level = _score_to_level_decision(score, thresholds)
    return dict(decision=decision, risk_level=level, risk_score=score, rule_score_raw=raw,
                list_basis=basis, hit_rules=hits, rule_version_ids=versions, thresholds=thresholds)
