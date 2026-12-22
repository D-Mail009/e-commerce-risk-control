"""向本地演示服务按时间顺序提交场景。仅注册事实直写 MySQL。"""

import argparse
import json
import os
import secrets
import sys
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import config, database as db
from core.response import BJ_TZ, DATETIME_FMT, from_bj_str


def build_fixture(day, batch, scenario, history=0, fault=None, fixture=None):
    buyers, events = [], []
    phone_start = zlib.crc32(batch.encode("ascii")) % 100000 * 1000
    base = day.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)

    def register(code, minute, device=None, ip="10.10.1.2"):
        number = batch + "-" + code
        user = dict(user_id="U-" + number, device_id="D-" + (device or number), ip=ip)
        buyers.append((user, base + timedelta(minutes=minute), "136%08d" % (phone_start + len(buyers))))
        return user

    def emit(user, seconds, kind, **fields):
        moment = base + timedelta(seconds=seconds)
        events.append(dict(user, event_no=batch + "-E" + str(len(events)), event_type=kind,
                           event_time=moment.strftime(DATETIME_FMT), **fields))

    def coupon(user, second):
        emit(user, second, "coupon_receive", coupon_record_no=batch + "-C" + str(len(events)),
             coupon_code="SALE", coupon_name="满300减150", face_value="150.00")

    def order(user, second, amount, address, phone):
        number = batch + "-O" + str(len(events))
        emit(user, second, "order_create", order_no=number, category="数码", amount=amount,
             shipping_address=address, shipping_phone=phone)
        return number

    people = [register("H" + str(i), -45 * 1440) for i in range(min(800, (history + 4) // 5))]
    for i in range(history):
        j = i // 5
        user = people[j % len(people)]
        t = -30 * 86400 + int(i * 28 * 86400 / history)
        phone = buyers[j % len(people)][2]
        address = "演示地址-" + user["user_id"]
        if i % 5 == 0:
            emit(user, t, "login", login_channel="app")
        elif i % 5 == 1:
            coupon(user, t)
        elif i % 5 == 2:
            history_order = order(user, t, "200.00", address, phone)
        elif i % 5 == 3:
            emit(user, t, "order_pay", order_no=history_order, pay_amount="200.00", pay_method="wechat")
        else:
            emit(user, t, "after_sale_apply", order_no=history_order, after_sale_no=batch + "-H" + str(i),
                 refund_amount="50.00", refund_reason="other", shipping_phone=phone, shipping_address=address)

    if scenario in ("coupon", "all"):
        users = [register(str(i), minute, batch + "-M01", "114.242.1.9")
                 for i, minute in enumerate((599, 600.5, 601, 602, 603, 603.5), 1)]
        for u, sec in zip(users[:4], (5, 72, 150, 220)):
            coupon(u, 36000 + sec)
    if scenario in ("refund", "all"):
        address = "演示园区-" + batch
        for i in range(5):
            u = register("R" + str(i), -60 * 1440)
            phone = buyers[-1][2]
            t = 13 * 3600 if i == 4 else -86400 * (5 - i)
            amount = "2500.00" if i == 4 else "99.00"
            number = order(u, t, amount, address, phone)
            emit(u, t + 30, "order_pay", order_no=number, pay_amount=amount, pay_method="alipay")
            refunds = [(51000, "2500.00"), (52500, "1800.00")] if i == 4 else [(t + 60, amount)]
            for second, money in refunds:
                emit(u, second, "after_sale_apply", order_no=number, after_sale_no=batch + "-A" + str(second),
                     refund_amount=money, refund_reason="not_received", shipping_phone=phone,
                     shipping_address=address)
    if scenario in ("shared", "all"):
        coupon(register("301", -60 * 1440, ip="198.51.100.88"), 54000)
    if scenario in ("review20", "all"):
        # 每台设备两次领券，保持注册聚集 + 代理新号为 65 分，避免第 3 次触发额外规则。
        actor = register("REVIEW", 940, ip="10.50.0.2")
        for i in range(10):
            device = batch + "-CLUSTER-" + str(i)
            for j in range(3):
                peer = register(f"P{i}-{j}", 950, device, "10.50.0.2")
            for j in range(2):
                coupon(dict(actor, device_id=peer["device_id"]), 57600 + 2 * i + j)
    if scenario in ("reject20", "all"):
        actor = register("REJECT", 940, ip="198.51.100.88")
        for i in range(20):
            coupon(actor, 61200 + i)
    if fixture == "demo":
        # 核心账号共享四类实体，外围账号各共享一种，截取后仍能核对四类路径。
        subnet = zlib.crc32(batch.encode("ascii"))
        shared_ip = f"10.50.{1 + subnet % 254}.{1 + subnet // 254 % 254}"
        shared_phone = "137%08d" % phone_start
        for i in range(23):
            core = i < 5 or i == 22
            device = batch + "-GRAPH" if core or i % 4 == 0 else None
            ip = shared_ip if core or i % 4 == 1 else f"10.51.1.{i}"
            peer = register("G" + str(i), 970, device, ip)
            address = "演示图谱-" + batch if core or i % 4 == 2 else "独立地址-" + peer["user_id"]
            phone = shared_phone if core or i % 4 == 3 else buyers[-1][2]
            order(peer, 62000 + i, "200.00", address, phone)
        old = register("EXPIRED", -50 * 1440, ip="198.51.100.88")
        coupon(old, -35 * 86400)
        coupon(old, 63000)
    if scenario == "fault":
        actor = register("FAULT", -60 * 1440)
        emit(actor, 64800, "login", login_channel="web", simulate_fault=fault)
        number = order(actor, 64810, "299.00", "故障演示-" + batch, buyers[-1][2])
        emit(actor, 64820, "order_pay", order_no=number, pay_amount="299.00", pay_method="wechat",
             simulate_fault=fault)
    elif fault and events:
        events[-1]["simulate_fault"] = fault
    events.sort(key=lambda event: event["event_time"])
    return buyers, events


def prepare_buyers(buyers):
    # 每批使用独立编号，冲突即回滚整批注册，不改已有行。
    devices = {}
    with db.transaction() as conn:
        for user, registered, phone in buyers:
            utc = from_bj_str(registered.strftime(DATETIME_FMT))
            device = user["device_id"]
            if device not in devices:
                devices[device] = db.execute_insert(conn, """
                    INSERT INTO devices(device_no,first_seen_at,last_seen_at) VALUES (%s,%s,%s)
                    """, (device, utc, utc))
            db.execute(conn, """
                INSERT INTO buyers(buyer_no,account_name,phone,reg_time,reg_ip,device_id)
                VALUES (%s,%s,%s,%s,%s,%s)
                """, (user["user_id"], user["user_id"], phone, utc, user["ip"], devices[device]))


def post(path, body, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    port = int(os.getenv("DEMO_API_PORT", "8000"))
    request = Request(f"http://127.0.0.1:{port}/api/" + path, json.dumps(body).encode(), headers)
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
    except HTTPError as error:
        result = json.load(error)
    if result["code"]:
        raise SystemExit(f'{body.get("event_no", path)} {result["code"]} {result["message"]}')
    return result["data"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=["coupon", "refund", "shared", "review20", "reject20",
                                               "fault", "all", "history"],
                        default="all")
    parser.add_argument("--history", type=int, default=0)
    parser.add_argument("--fault", choices=["timeout", "exception"])
    parser.add_argument("--fixture", choices=["demo"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.scenario == "fault" and not args.fault:
        parser.error("故障场景需要 --fault timeout 或 --fault exception")
    if not 0 <= args.history <= 10000 or (args.scenario == "history" and not args.history):
        parser.error("历史数量应为 0~10000，单独生成历史时须大于 0")
    batch = secrets.token_hex(6).upper()
    buyers, events = build_fixture(datetime.now(BJ_TZ), batch, args.scenario, args.history, args.fault, args.fixture)
    print(f"批次 {batch}，注册 {len(buyers)} 人，事件 {len(events)} 条")
    if args.dry_run:
        return
    if config.DB_HOST not in ("localhost", "127.0.0.1", "::1") or not config.DB_USER:
        parser.error("仅支持已配置 DB_USER 的本地演示库")
    token = post("auth/login", {"username": "admin_a", "password": os.getenv("DEMO_PASSWORD", "123456")})["token"]
    if args.fixture == "demo":
        reviewer = post("auth/login", {"username": "reviewer_a",
                                      "password": os.getenv("DEMO_REVIEWER_PASSWORD", "123456")})["token"]
    try:
        prepare_buyers(buyers)
    finally:
        db.close_pool()
    for index, event in enumerate(events, 1):
        result = post("events/ingest", event, token)
        if args.fixture == "demo" and event["user_id"] == "U-" + batch + "-G0":
            if result["decision"] == "review" and result["case_created"] and not result["idempotent_replay"]:
                path = "cases/" + result["case_no"]
                post(path + "/claim", {"round_no": 1}, reviewer)
                post(path + "/dispose", dict(round_no=1, conclusion="manual_pass", reason="演示核实正常订单"), reviewer)
                print("可归档样例", result["case_no"])
            else:
                print("当前策略未产生预期人审案件，跳过可归档样例")
        if index > args.history or index % 500 == 0 or result["fault_type"] != "none":
            print(index, result["event_no"], result["decision"], result["risk_score"],
                  result["case_no"], result["fault_type"])


if __name__ == "__main__":
    main()
