import math
import re

from domain.enums import EVENT_TYPES, VERIFY_METHODS

FEATURE_DEFAULTS = {
    "user_reg_age_hours": 0, "same_device_reg_users_24h": 1, "same_ip_reg_users_24h": 1,
    "same_device_coupon_cnt_1h": 0, "same_ip_coupon_cnt_1h": 0, "same_user_coupon_cnt_1h": 0,
    "same_device_order_cnt_1h": 0, "same_user_unpaid_order_cnt_24h": 0,
    "same_user_login_ip_city_diff": False, "same_user_order_pay_cnt_1h": 0,
    "same_address_refund_users_30d": 0, "same_phone_refund_rate_24h": 0.0,
    "same_user_high_value_refund_cnt_7d": 0, "is_proxy_or_idc_ip": False,
}
FEATURE_TYPES = {k: "bool" if type(v) is bool else "number" for k, v in FEATURE_DEFAULTS.items()}
ALLOWED_OPS_BY_TYPE = {"number": (">", ">=", "<", "<=", "=="), "bool": ("==",), "string": ("==", "in")}


def validate_conditions(conditions_json) -> list[str]:
    if not isinstance(conditions_json, dict) or set(conditions_json) != {"groups"}:
        return ["条件根对象必须是仅包含 groups 的 JSON 对象"]
    groups = conditions_json["groups"]
    if not isinstance(groups, list) or not 1 <= len(groups) <= 2:
        return ["条件组数量必须为 1~2 组"]
    errors = []
    total = 0
    for num, group in enumerate(groups, 1):
        label = f"第 {num} 组"
        if not isinstance(group, dict) or set(group) != {"conditions", "logic"}:
            errors.append(label + "仅允许 logic、conditions，禁止嵌套")
            continue
        if group["logic"] != "AND":
            errors.append(label + " logic 必须为 AND")
        conditions = group["conditions"]
        if not isinstance(conditions, list) or not conditions:
            errors.append(label + "不能为空")
            continue
        total += len(conditions)
        if len(conditions) > 5:
            errors.append(label + "条件数不能超过 5 条")
            continue
        for index, condition in enumerate(conditions, 1):
            pos = label + f"第 {index} 条"
            if not isinstance(condition, dict) or set(condition) != {"feature", "op", "value"}:
                errors.append(pos + "字段缺失或含未知字段")
                continue
            key, value = condition["feature"], condition["value"]
            if not isinstance(key, str) or key not in FEATURE_TYPES:
                errors.append(pos + "特征名非法")
                continue
            kind = FEATURE_TYPES[key]
            if condition["op"] not in ALLOWED_OPS_BY_TYPE[kind]:
                errors.append(pos + "操作符不适用于该特征类型")
            if kind == "bool" and type(value) is not bool:
                errors.append(pos + "布尔特征仅接受 true/false")
            if kind == "number" and not (type(value) is int or type(value) is float and math.isfinite(value)):
                errors.append(pos + "数值特征仅接受有限数字")
    if total > 10:
        errors.append("整条规则条件总数不能超过 10 条")
    return errors


def validate_rule_payload(rule_code, rule_name, event_type, score, conditions, change_reason,
                          verify_method, is_create) -> list[str]:
    errors = []
    if is_create and not re.fullmatch("[A-Z0-9-]{2,32}", rule_code or ""):
        errors.append("规则编码须为 2~32 位大写字母、数字或连字符")
    if not 2 <= len(rule_name.strip()) <= 40:
        errors.append("规则名称须为 2~40 字")
    if event_type not in ("all", *EVENT_TYPES):
        errors.append("事件类型非法")
    if type(score) is not int or not 1 <= score <= 100:
        errors.append("分值须为 1~100 的整数")
    if not 5 <= len(change_reason.strip()) <= 200:
        errors.append("变更原因须为 5~200 字")
    if verify_method not in VERIFY_METHODS:
        errors.append("验证方式非法")
    return errors + validate_conditions(conditions)
