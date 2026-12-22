"""生成一次性冻结的合成特征快照。按场景预标注，不载入规则、不调用求值器。"""
import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from domain.ast_validator import FEATURE_DEFAULTS
from domain.enums import EVENT_TYPES

VERSION = "v1"
SETS = {"debug": (600, 18473), "independent": (400, 61427), "demo": (60, 90371)}
FRAUD = ["批量领券"]*10 + ["团伙退货"]*6 + ["老号骗退"]*2 + ["盗用账号"]*2
NORMAL = ["校园共享IP", "家庭共用设备", "大促高频下单", "普通购物", "正常售后"]


def make_sample(rng, sample_id, label, scenario):
    kind = rng.choice(EVENT_TYPES)
    count = rng.randint
    f = dict(FEATURE_DEFAULTS, user_reg_age_hours=count(1, 25000),
             same_user_login_ip_city_diff=rng.random() < .12, is_proxy_or_idc_ip=rng.random() < .05)
    hits = dict(black=[], white=[], grey=[])
    if scenario == "批量领券":
        kind = "coupon_receive"
        f.update(user_reg_age_hours=count(0, 8), is_proxy_or_idc_ip=rng.random() < .95,
                 same_device_reg_users_24h=count(4, 36), same_device_coupon_cnt_1h=count(4, 45))
    elif scenario in ("团伙退货", "老号骗退"):
        kind = "after_sale_apply"
        f.update(same_address_refund_users_30d=count(4, 20), same_user_high_value_refund_cnt_7d=count(1, 5))
        if scenario == "团伙退货":
            f.update(user_reg_age_hours=count(1, 72), same_device_reg_users_24h=count(4, 14))
        else:
            f.update(user_reg_age_hours=count(600, 20000))
    elif scenario == "盗用账号":
        kind = rng.choice(("login", "order_pay"))
        f.update(same_user_login_ip_city_diff=True, is_proxy_or_idc_ip=True)
    elif scenario == "校园共享IP":
        f.update(same_ip_reg_users_24h=count(20, 100), same_ip_coupon_cnt_1h=count(10, 200))
    elif scenario == "家庭共用设备":
        f.update(same_device_reg_users_24h=count(2, 5), same_device_coupon_cnt_1h=count(1, 5))
    elif scenario == "大促高频下单":
        kind = rng.choice(("order_create", "order_pay"))
        f.update(same_device_order_cnt_1h=count(5, 18), same_user_unpaid_order_cnt_24h=count(0, 6),
                 same_user_order_pay_cnt_1h=count(1, 5))
    elif scenario == "正常售后":
        kind = "after_sale_apply"
        f.update(same_address_refund_users_30d=count(1, 3), same_user_high_value_refund_cnt_7d=count(0, 1))
    if kind == "coupon_receive":
        f["same_user_coupon_cnt_1h"] = count(1, 2)
        f["same_device_coupon_cnt_1h"] = max(f["same_device_coupon_cnt_1h"], f["same_user_coupon_cnt_1h"])
        f["same_ip_coupon_cnt_1h"] += f["same_device_coupon_cnt_1h"]
    elif kind == "order_create":
        for key in ("same_device_order_cnt_1h", "same_user_unpaid_order_cnt_24h"):
            f[key] += 1
    elif kind == "order_pay":
        f["same_user_order_pay_cnt_1h"] += 1
    elif kind == "after_sale_apply":
        f["same_address_refund_users_30d"] = max(1, f["same_address_refund_users_30d"])
        f["same_phone_refund_rate_24h"] = round(rng.uniform(.05, 1), 2)
    # 合成情景中部分主体有过往处置记录。共享网络也可能连带命中。
    p = rng.random()
    color = None
    if scenario in ("盗用账号", "老号骗退"):
        color = "black" if p < .4 else "grey" if p < .72 else None
    elif scenario == "校园共享IP" and p < .1:
        color = "black"
    elif p < .08:
        color = "grey"
    elif scenario == "普通购物" and p < .24:
        color = "white"
    if color:
        if scenario == "校园共享IP":
            hits[color].append(dict(dimension="ip", value="198.51.100.88"))
        else:
            hits[color].append(dict(dimension="device", value="DEV-" + sample_id.upper()))
    return dict(sample_id=sample_id, label=label, scenario=scenario, event_type=kind, features=f, list_hits=hits)


def generate(name):
    size, seed = SETS[name]
    rng = random.Random(seed)
    labels = [(label, scenarios[i % len(scenarios)]) for label, scenarios in
              (("fraud", FRAUD), ("normal", NORMAL)) for i in range(size//2)]
    rng.shuffle(labels)
    return dict(version=VERSION, split=name, seed=seed, samples=[
        make_sample(rng, f"{name}-{i:04d}", *pair) for i, pair in enumerate(labels, 1)])


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def freeze(folder):
    folder.mkdir(parents=True, exist_ok=False)
    manifest = {}
    for name in SETS:
        data = generate(name)
        manifest[name] = digest(data)
        with (folder / (name+".json")).open("x", encoding="utf-8") as f:
            rows = data.pop("samples")
            f.write(json.dumps(data)[:-1] + ', "samples": [\n')
            f.write(",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows))
            f.write("\n]}\n")
    (folder/"manifest.json").write_text(json.dumps(manifest, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    freeze(parser.parse_args().folder)
