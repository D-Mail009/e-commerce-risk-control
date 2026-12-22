"""生成 5000 条拟真电商风险事件并覆盖全部业务功能。

仅向本地演示库写入。买卖家/设备注册事实直写 MySQL，其余事件与业务操作全部经 HTTP API 完成，
因此案件、命中证据、业务单据联动、恢复批次与审计哈希链都保持真实一致。

用法（先启动后端，需开启故障注入以生成降级事件）：
    $env:DB_USER='root'; $env:DB_PASSWORD='123456'
    .\.venv\Scripts\python.exe -B scripts\generate_demo_data.py --api-port 8011
"""

import argparse
import http.client
import io
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta, time as dtime, timezone
from decimal import Decimal
from pathlib import Path

import pymysql

BJ = timezone(timedelta(hours=8))
NOW = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=8)).replace(microsecond=0)
LATEST = NOW - timedelta(minutes=4)

# ---------------------------------------------------------------------------
# HTTP 客户端（保持长连接，顺序提交）
# ---------------------------------------------------------------------------


class Api:
    def __init__(self, port: int):
        self.port = port
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)

    def _reconnect(self):
        try:
            self.conn.close()
        except Exception:
            pass
        self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)

    def call(self, method, path, body=None, token=None, raw=None, content_type="application/json",
             allow=()):
        headers = {"Content-Type": content_type}
        if token:
            headers["Authorization"] = "Bearer " + token
        data = raw if raw is not None else (json.dumps(body, ensure_ascii=False).encode("utf-8")
                                            if body is not None else None)
        last = None
        for attempt in range(3):
            try:
                self.conn.request(method, "/api/" + path, body=data, headers=headers)
                resp = self.conn.getresponse()
                text = resp.read().decode("utf-8")
                parsed = json.loads(text)
                if parsed.get("code") not in (0, *allow):
                    raise RuntimeError(f"{method} {path} -> code={parsed.get('code')} {parsed.get('message')} "
                                       f"data={json.dumps(parsed.get('data'), ensure_ascii=False)[:300]}")
                return parsed
            except (http.client.HTTPException, ConnectionError, OSError) as exc:
                last = exc
                self._reconnect()
                time.sleep(0.5)
        raise RuntimeError(f"HTTP 请求失败 {method} {path}: {last}")

    def login(self, username, password="123456"):
        return self.call("POST", "auth/login", {"username": username, "password": password})["data"]["token"]


def multipart(field, filename, content: bytes, content_type):
    boundary = "----RISKSIMBOUNDARY" + str(int(time.time() * 1000))
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {content_type}\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    return head + content + tail, "multipart/form-data; boundary=" + boundary


# ---------------------------------------------------------------------------
# 生成器状态与基础工具
# ---------------------------------------------------------------------------

rng = random.Random(20261222)
EVENTS = []          # {"t": bj naive datetime, "payload": dict(不含 event_time), "tag": str|None}
BUYERS = {}          # buyer_no -> record
DEVICES = {}         # device_no -> {"first": bj dt, "last": bj dt}
USED_PHONES = set()
RESERVED_PHONES = {"13900001111", "13800138000", "13911112222", "13800139001", "13900139002"}
COUNTERS = {"order": 0, "coupon": 0, "aftersale": 0}
ORDER_AMOUNTS = {}   # order_no -> amount str (辅助生成支付/退款)


def money(v):
    return str(Decimal(str(v)).quantize(Decimal("0.01")))


def fmt_bj(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def ts(days_ago, hour, minute=0, second=0):
    day = (NOW - timedelta(days=days_ago)).date()
    t = datetime.combine(day, dtime(hour, minute, second))
    if t > LATEST:
        t = LATEST - timedelta(minutes=rng.randint(180, 420))
    return t


def ts_ago(hours, minutes=0):
    return (NOW - timedelta(hours=hours, minutes=minutes)).replace(second=rng.randint(0, 59))


def next_phone():
    prefixes = ("138", "139", "137", "136", "135", "150", "151", "152", "158", "159",
                "186", "187", "188", "189", "177", "176", "199", "133", "153", "181")
    while True:
        p = rng.choice(prefixes) + "".join(rng.choice("0123456789") for _ in range(8))
        if p not in USED_PHONES and p not in RESERVED_PHONES:
            USED_PHONES.add(p)
            return p


def rand_normal_ip():
    net = rng.choice(("10.10", "10.20", "10.30", "172.16.10", "172.16.20", "192.168.20"))
    if net.count(".") == 1:
        return f"{net}.{rng.randint(1, 250)}.{rng.randint(2, 250)}"
    return f"{net}.{rng.randint(2, 250)}"


def rand_idc_ip():
    kind = rng.choice(("10.40", "10.50", "172.16.30", "192.168.30", "114.242", "198.51.100", "203.0.113"))
    if kind == "198.51.100":
        return f"198.51.100.{rng.randint(2, 200)}"
    if kind == "203.0.113":
        return f"203.0.113.{rng.randint(2, 200)}"
    if kind == "192.168.30":
        return f"192.168.30.{rng.randint(2, 250)}"
    if kind == "172.16.30":
        return f"172.16.30.{rng.randint(2, 250)}"
    return f"{kind}.{rng.randint(1, 250)}.{rng.randint(2, 250)}"


DISTRICTS = [
    ("广东省", "深圳市", "南山区", "粤海街道"), ("广东省", "深圳市", "福田区", "福田街道"),
    ("广东省", "深圳市", "宝安区", "新安街道"), ("广东省", "广州市", "天河区", "天河南街道"),
    ("广东省", "广州市", "海珠区", "琶洲街道"), ("上海市", "上海市", "浦东新区", "陆家嘴街道"),
    ("上海市", "上海市", "徐汇区", "徐家汇街道"), ("北京市", "北京市", "朝阳区", "三里屯街道"),
    ("北京市", "北京市", "海淀区", "中关村街道"), ("浙江省", "杭州市", "西湖区", "文三路街道"),
    ("四川省", "成都市", "武侯区", "浆洗街街道"), ("湖北省", "武汉市", "洪山区", "珞南街道"),
    ("江苏省", "苏州市", "工业园区", "湖西社区"), ("福建省", "厦门市", "思明区", "莲前街道"),
]
SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈"
GIVEN = ["伟", "芳", "娜", "敏", "静", "丽", "强", "磊", "军", "洋", "勇", "艳", "杰", "涛", "明", "超",
         "秀兰", "子涵", "雨桐", "浩然", "梓轩", "思远", "嘉怡", "欣怡", "浩宇", "一诺", "可馨", "泽宇"]


def rand_name():
    return rng.choice(SURNAMES) + rng.choice(GIVEN) + (str(rng.randint(1, 99)) if rng.random() < 0.4 else "")


def normal_address(idx):
    p, c, d, s = DISTRICTS[idx % len(DISTRICTS)]
    return f"{p}{c}{d}{s}{idx + 1}号{rng.randint(1, 28)}栋{rng.randint(1, 6)}单元{rng.randint(101, 2806)}室"


PRODUCTS = [
    ("数码", "华为 Mate 60 Pro 12GB+512GB 雅川青", 6999.00),
    ("数码", "小米 14 Ultra 16GB+512GB 黑色", 6499.00),
    ("数码", "Anker 20000mAh 快充移动电源", 199.00),
    ("数码", "罗技 MX Master 3S 无线鼠标", 599.00),
    ("数码", "绿联 雷电4 扩展坞 11合1", 459.00),
    ("服饰", "优衣库 摇粒绒立领外套 男款", 249.00),
    ("服饰", "Nike Air Zoom Pegasus 41 跑步鞋", 899.00),
    ("服饰", "纯棉圆领长袖T恤 白色 XL", 79.00),
    ("服饰", "波司登 轻薄羽绒服 女款", 629.00),
    ("家居", "全友家居 实木北欧风餐桌椅组合", 2680.00),
    ("家居", "网易严选 乳胶护颈枕 标准款", 159.00),
    ("家居", "苏泊尔 不粘炒锅 32cm", 229.00),
    ("家居", "南极人 四件套 1.8m床", 189.00),
    ("美妆", "兰蔻 小黑瓶精华肌底液 50ml", 1080.00),
    ("美妆", "完美日记 名片唇釉 001 豆沙色", 69.00),
    ("美妆", "薇诺娜 特护霜 50g 敏感肌", 268.00),
    ("食品", "三只松鼠 每日坚果礼盒 750g", 89.90),
    ("食品", "阳澄湖大闸蟹礼券 8只装", 328.00),
    ("食品", "五常大米 稻花香2号 5kg", 69.90),
    ("母婴", "babycare 婴儿纸尿裤 L码 96片", 139.00),
    ("母婴", "飞鹤 星飞帆卓睿 3段 750g", 268.00),
    ("母婴", "babycare 恒温调奶器 1.3L", 299.00),
    ("运动", "迪卡侬 20L 轻便双肩背包", 99.90),
    ("运动", "Keep 智能跳绳 计数款", 129.00),
    ("运动", "李宁 专业减震跑步鞋 男款", 399.00),
    ("家电", "美的 1.5匹 新一级能效变频空调", 2699.00),
    ("家电", "戴森 V12 Detect Slim 无线吸尘器", 3699.00),
    ("家电", "小熊 电煮锅 多功能 1.5L", 129.00),
    ("图书", "《深入理解计算机系统》原书第3版", 139.00),
    ("图书", "《活着》余华 精装版", 45.00),
    ("图书", "《明朝那些事儿》全套9册", 268.00),
    ("生鲜", "智利车厘子 JJ级 2.5kg 礼盒装", 199.00),
    ("生鲜", "挪威三文鱼刺身中段 300g", 88.00),
    ("生鲜", "赣南脐橙 5kg 新鲜采摘", 49.90),
]
COUPONS = [
    ("SALE-150", "满300减150", "150.00"),
    ("SALE-100", "满200减100", "100.00"),
    ("SALE-50", "满99减50", "50.00"),
    ("SALE-30", "满59减30", "30.00"),
    ("NEW-20", "新人20元无门槛券", "20.00"),
    ("SALE-10", "无门槛10元券", "10.00"),
]


def new_user(code, device_no=None, ip=None, reg=None, phone=None, name=None):
    buyer_no = "U-" + code
    assert re.fullmatch(r"[A-Z0-9-]{1,32}", buyer_no), buyer_no
    device_no = device_no or ("DEV-" + code)
    assert re.fullmatch(r"[A-Z0-9-]{1,64}", device_no), device_no
    ip = ip or rand_normal_ip()
    if reg is None:
        reg = NOW - timedelta(days=rng.randint(60, 500), hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
    phone = phone or next_phone()
    record = dict(buyer_no=buyer_no, account_name=name or rand_name(), phone=phone, reg_time=reg,
                  reg_ip=ip, device_no=device_no, ip=ip)
    BUYERS[buyer_no] = record
    dev = DEVICES.setdefault(device_no, {"first": reg, "last": reg})
    dev["first"] = min(dev["first"], reg)
    dev["last"] = max(dev["last"], reg)
    return record


def _append(sink, t, user, kind, fields, tag):
    p = {"event_type": kind, "user_id": user["buyer_no"], "device_id": user["device_no"], "ip": user["ip"]}
    p.update(fields)
    sink.append({"t": t, "payload": p, "tag": tag})


def ev_login(sink, t, user, tag=None, fault=None):
    fields = {"login_channel": rng.choice(("app", "mini_program", "web"))}
    if fault:
        fields["simulate_fault"] = fault
    return _append(sink, t, user, "login", fields, tag)


def ev_coupon(sink, t, user, tag=None, face=None, code=None, name=None, fault=None):
    COUNTERS["coupon"] += 1
    no = f"CPN-SIM-{COUNTERS['coupon']:06d}"
    coupon = rng.choice(COUPONS)
    fields = {"coupon_record_no": no, "coupon_code": code or coupon[0], "coupon_name": name or coupon[1],
              "face_value": face or coupon[2]}
    if fault:
        fields["simulate_fault"] = fault
    _append(sink, t, user, "coupon_receive", fields, tag)
    return no


def ev_order(sink, t, user, product=None, address=None, phone=None, amount=None, tag=None, fault=None):
    COUNTERS["order"] += 1
    no = f"ORD-SIM-{COUNTERS['order']:06d}"
    product = product or rng.choice(PRODUCTS)
    amount = money(amount or product[2])
    fields = {"order_no": no, "product_name": product[1], "category": product[0], "amount": amount,
              "shipping_address": address or normal_address(COUNTERS["order"] + 20000),
              "shipping_phone": phone or user["phone"]}
    if fault:
        fields["simulate_fault"] = fault
    _append(sink, t, user, "order_create", fields, tag)
    ORDER_AMOUNTS[no] = amount
    return no


def ev_pay(sink, t, user, order_no, amount=None, tag=None, fault=None):
    fields = {"order_no": order_no, "pay_amount": money(amount or ORDER_AMOUNTS[order_no]),
              "pay_method": rng.choice(("alipay", "wechat", "bank_card"))}
    if fault:
        fields["simulate_fault"] = fault
    _append(sink, t, user, "order_pay", fields, tag)
    return order_no


def ev_refund(sink, t, user, order_no, amount=None, address=None, phone=None, reason=None, tag=None,
              fault=None):
    COUNTERS["aftersale"] += 1
    no = f"AFS-SIM-{COUNTERS['aftersale']:06d}"
    fields = {"after_sale_no": no, "order_no": order_no, "refund_amount": money(amount or ORDER_AMOUNTS[order_no]),
              "refund_reason": reason or rng.choice(("not_received", "damaged", "quality_issue", "other")),
              "shipping_phone": phone or user["phone"],
              "shipping_address": address or normal_address(COUNTERS["order"] + 30000)}
    if fault:
        fields["simulate_fault"] = fault
    _append(sink, t, user, "after_sale_apply", fields, tag)
    return no


def old_user(code, days=None, ip=None, phone=None, device_no=None):
    reg = NOW - timedelta(days=days or rng.randint(90, 600), hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
    return new_user(code, device_no=device_no, ip=ip, reg=reg, phone=phone or next_phone())


# ---------------------------------------------------------------------------
# 场景数据
# ---------------------------------------------------------------------------

ADDR_RING1 = "广东省深圳市福田区福华三路88号A座1502"
ADDR_BLACK = "广东省深圳市龙华区龙华街道清湖路88号"
ADDR_GRAPH = "广东省广州市番禺区大学城外环东路100号"
PHONE_GRAPH = "13911112222"
TARGET_BUYER = {}


def scenario_farms():
    """10 个羊毛党设备：同设备聚集 + 代理 IP + 1 小时多次领券。"""
    days = [27, 24, 20, 16, 13, 9, 7, 5, 3, 1]
    if NOW.hour >= 3:
        days.append(0)  # 当天再放一个团伙，保证“今日”大盘有拦截与命中
    for i, day in enumerate(days):
        if day == 0:
            base = (NOW - timedelta(hours=2)).replace(second=0, microsecond=0)
        else:
            base = ts(day, 10 + (i % 5), 5, 0)
        device = f"DEV-FARM-{i:02d}"
        ip = f"10.50.{20 + i}.2"
        users = [new_user(f"FARM{i}-B{b}", device, ip, base - timedelta(hours=3, minutes=15 * b))
                 for b in range(4)]
        ev_login(EVENTS, base + timedelta(minutes=1), users[0], f"farm{i}_login0")
        ev_login(EVENTS, base + timedelta(minutes=2), users[1], f"farm{i}_login1")
        ev_coupon(EVENTS, base + timedelta(minutes=5), users[0], f"farm{i}_c1", face="150.00")
        ev_coupon(EVENTS, base + timedelta(minutes=12), users[1], f"farm{i}_c2", face="150.00")
        ev_coupon(EVENTS, base + timedelta(minutes=20), users[2], f"farm{i}_c3", face="100.00")
        ev_coupon(EVENTS, base + timedelta(minutes=28), users[3], f"farm{i}_c4", face="100.00")
        ev_order(EVENTS, base + timedelta(minutes=40), users[2], rng.choice(PRODUCTS),
                 normal_address(9000 + i), users[2]["phone"], tag=f"farm{i}_order")


def scenario_review20():
    """同一用户连续 20 次人审，合并为一个 20 条事件的案件。"""
    base = ts(4, 19, 0, 0)
    ip = "10.50.0.2"
    actor = new_user("REVIEW20", ip=ip, reg=base - timedelta(hours=2))
    devices = []
    for i in range(10):
        dev = f"DEV-RV20-{i:02d}"
        for j in range(3):
            new_user(f"RV20P{i}{j}", dev, ip, base - timedelta(minutes=45) + timedelta(seconds=10 * (i * 3 + j)))
        devices.append(dev)
    for i in range(20):
        u = dict(actor, device_no=devices[i // 2])
        ev_coupon(EVENTS, base + timedelta(minutes=1 + 2 * i), u, f"rv20_{i}", face="20.00")


def scenario_reject20():
    """黑名单 IP 上同一用户连续 20 次拦截，各自独立建案。"""
    base = ts(6, 20, 0, 0)
    actor = old_user("REJECT20", days=120, ip="198.51.100.88")
    for i in range(20):
        ev_coupon(EVENTS, base + timedelta(minutes=1 + i), actor, f"rj20_{i}", face="50.00")


def scenario_ring1():
    """主退款团伙：地址聚集 + 高额退款 + 合并 + 人审放行 + 改判恢复。"""
    addr = ADDR_RING1

    r1 = old_user("RING1-R1")
    t = ts(10, 10, 15, 0)
    o = ev_order(EVENTS, t, r1, rng.choice(PRODUCTS), addr, r1["phone"], amount="2000.00")
    ev_pay(EVENTS, t + timedelta(minutes=2), r1, o)
    ev_refund(EVENTS, t + timedelta(minutes=20), r1, o, "2000.00", addr, r1["phone"], tag="ring1_r1_refund")

    r0 = old_user("RING1-R0")
    t = ts(9, 10, 0, 0)
    o = ev_order(EVENTS, t, r0, rng.choice(PRODUCTS), addr, r0["phone"], amount="1200.00")
    ev_pay(EVENTS, t + timedelta(minutes=2), r0, o)
    ev_refund(EVENTS, t + timedelta(minutes=25), r0, o, "1200.00", addr, r0["phone"], tag="ring1_r0_refund")

    r2 = old_user("RING1-R2")
    t = ts(8, 14, 0, 0)
    o = ev_order(EVENTS, t, r2, rng.choice(PRODUCTS), addr, r2["phone"], amount="1800.00")
    ev_pay(EVENTS, t + timedelta(minutes=2), r2, o)
    ev_refund(EVENTS, ts(8, 14, 10, 0), r2, o, "1800.00", addr, r2["phone"], tag="ring1_r2_refund1")
    ev_refund(EVENTS, ts(8, 14, 35, 0), r2, o, "1200.00", addr, r2["phone"], tag="ring1_r2_refund2")

    tp3 = old_user("RING1-TP3")
    t = ts(7, 14, 0, 0)
    o = ev_order(EVENTS, t, tp3, rng.choice(PRODUCTS), addr, tp3["phone"], amount="2500.00")
    ev_pay(EVENTS, t + timedelta(minutes=2), tp3, o)
    ev_refund(EVENTS, ts(7, 14, 10, 0), tp3, o, "2500.00", addr, tp3["phone"], tag="ring1_tp3_refund")

    r4 = old_user("RING1-R4")
    t = ts(6, 9, 30, 0)
    o = ev_order(EVENTS, t, r4, rng.choice(PRODUCTS), addr, r4["phone"], amount="199.00")
    ev_refund(EVENTS, t + timedelta(minutes=15), r4, o, "99.00", addr, r4["phone"], tag="ring1_r4_refund")

    t = ts(5, 11, 0, 0)
    r5 = new_user("RING1-R5", ip="10.50.61.5", reg=t - timedelta(hours=3))
    o = ev_order(EVENTS, t, r5, rng.choice(PRODUCTS), addr, r5["phone"], amount="1500.00")
    ev_pay(EVENTS, t + timedelta(minutes=2), r5, o)
    ev_refund(EVENTS, t + timedelta(minutes=12), r5, o, "1500.00", addr, r5["phone"], tag="ring1_r5_refund")


def scenario_rings():
    """5 个中额退款团伙 + 1 个低额地址聚集 + 1 个双人共用地址。"""
    settings = [(2, 23), (3, 19), (4, 15), (5, 11), (6, 8)]
    for idx, (phone_seed, day) in enumerate(settings, start=2):
        addr = f"广东省东莞市南城街道鸿福路{idx * 17 + 6}号{idx + 2}栋{idx + 1}单元1202室"
        base_minute = 18 + idx
        for b in range(3):
            u = old_user(f"RING{idx}-B{b}")
            t = ts(day, 9 + b, base_minute, 0)
            amount = money(rng.choice((1200, 1500, 1800, 2200, 2600)))
            o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), addr, u["phone"], amount=amount)
            ev_pay(EVENTS, t + timedelta(minutes=2), u, o)
            ev_refund(EVENTS, t + timedelta(minutes=18), u, o, amount, addr, u["phone"], tag=f"ring{idx}_b{b}_refund")
        t = ts(day, 15, base_minute, 0)
        u = new_user(f"RING{idx}-NEW", ip=f"10.50.{70 + idx}.9", reg=t - timedelta(hours=4))
        amount = money(rng.choice((1600, 2000, 2400)))
        o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), addr, u["phone"], amount=amount)
        ev_pay(EVENTS, t + timedelta(minutes=2), u, o)
        ev_refund(EVENTS, t + timedelta(minutes=15), u, o, amount, addr, u["phone"], tag=f"ring{idx}_new_refund")

    # 低额退款聚集：第三人仅地址规则 45 分通过，第四人新号代理叠加为 75 分人审
    addr = "广东省佛山市禅城区季华五路22号1座803室"
    day = 13
    for b in range(3):
        u = old_user(f"RINGLOW-B{b}")
        t = ts(day, 10 + b, 20, 0)
        o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), addr, u["phone"], amount="299.00")
        ev_refund(EVENTS, t + timedelta(minutes=10), u, o, "199.00", addr, u["phone"], tag=f"ringlow_b{b}")
    t = ts(day, 16, 20, 0)
    u = new_user("RINGLOW-NEW", ip="10.50.79.10", reg=t - timedelta(hours=2))
    o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), addr, u["phone"], amount="599.00")
    ev_refund(EVENTS, t + timedelta(minutes=10), u, o, "500.00", addr, u["phone"], tag="ringlow_new_refund")

    # 双人共用地址：仅触发高额退款 25 分，均通过
    addr = "江苏省南京市建邺区江东中路188号2栋1101室"
    for b in range(2):
        u = old_user(f"RINGCONV-B{b}")
        t = ts(14, 11 + b, 10, 0)
        o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), addr, u["phone"], amount="1500.00")
        ev_pay(EVENTS, t + timedelta(minutes=1), u, o)
        ev_refund(EVENTS, t + timedelta(minutes=15), u, o, "1500.00", addr, u["phone"], tag=f"ringconv_b{b}")


def scenario_graph_ring():
    """25 人共用地址 / 设备 / IP / 手机号，触发 20 节点截断。"""
    base = ts(11, 13, 0, 0)
    core_device = "DEV-GRAPH-CORE"
    core_ip = "10.51.1.5"
    for i in range(25):
        core = i < 6 or i == 24
        code = f"GRAPH-{i:02d}"
        reg = NOW - timedelta(days=90 + i, hours=2)
        u = new_user(code, device_no=core_device if core else None,
                     ip=core_ip if core else rand_normal_ip(), reg=reg,
                     phone=PHONE_GRAPH if core else None)
        addr = ADDR_GRAPH
        t = base + timedelta(minutes=8 * i)
        amount = money(1500 + i * 10)
        o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), addr, PHONE_GRAPH if core else u["phone"], amount=amount)
        ev_refund(EVENTS, t + timedelta(minutes=5), u, o, amount, addr,
                  PHONE_GRAPH if core else u["phone"], tag=f"graph_refund_{i}")


def scenario_blacklist_hits():
    """覆盖黑名单五个维度及黑白冲突、已过期券。"""
    # 黑名单账号 U-FRAUD-888
    base = ts(14, 11, 0, 0)
    u = old_user("FRAUD-888", days=180)
    ev_login(EVENTS, base + timedelta(minutes=1), u, "blk_user_login0")
    ev_login(EVENTS, base + timedelta(minutes=3), u)
    ev_coupon(EVENTS, base + timedelta(minutes=6), u, "blk_user_coupon0", face="100.00")
    ev_coupon(EVENTS, base + timedelta(minutes=9), u, "blk_user_coupon1", face="50.00")
    ev_order(EVENTS, base + timedelta(minutes=15), u, rng.choice(PRODUCTS), normal_address(7101), u["phone"],
             tag="blk_user_order0")
    ev_order(EVENTS, base + timedelta(minutes=20), u, rng.choice(PRODUCTS), normal_address(7102), u["phone"],
             tag="blk_user_order1")

    # 黑名单手机号 13800138000
    base = ts(12, 10, 0, 0)
    u = old_user("BLKPHONE", phone="13800138000")
    o0 = ev_order(EVENTS, base + timedelta(minutes=1), u, rng.choice(PRODUCTS), normal_address(7201),
                  "13800138000", amount="399.00", tag="blk_phone_order0")
    ev_order(EVENTS, base + timedelta(minutes=8), u, rng.choice(PRODUCTS), normal_address(7202),
             "13800138000", amount="299.00", tag="blk_phone_order1")
    ev_refund(EVENTS, base + timedelta(minutes=20), u, o0, "199.00", normal_address(7201),
              "13800138000", tag="blk_phone_refund0")

    # 黑名单 IP 203.0.113.66
    base = ts(13, 15, 0, 0)
    u = old_user("BLKIP", ip="203.0.113.66")
    ev_login(EVENTS, base + timedelta(minutes=1), u, "blk_ip_login0")
    ev_login(EVENTS, base + timedelta(minutes=4), u)
    ev_coupon(EVENTS, base + timedelta(minutes=8), u, "blk_ip_coupon0", face="50.00")
    ev_order(EVENTS, base + timedelta(minutes=16), u, rng.choice(PRODUCTS), normal_address(7301), u["phone"],
             tag="blk_ip_order0")

    # 黑名单设备 DEV-BLK-002
    base = ts(15, 9, 0, 0)
    dev2 = "DEV-BLK-002"
    u = old_user("BLKDEV2", device_no=dev2)
    ev_login(EVENTS, base + timedelta(minutes=1), u, "blk_dev2_login0")
    ev_coupon(EVENTS, base + timedelta(minutes=6), u, "blk_dev2_coupon0", face="100.00")
    ev_coupon(EVENTS, base + timedelta(minutes=11), u, "blk_dev2_coupon1", face="50.00")
    ev_login(EVENTS, base + timedelta(minutes=20), u, "blk_dev2_login1")
    ev_order(EVENTS, base + timedelta(minutes=26), u, rng.choice(PRODUCTS), normal_address(7401), u["phone"],
             tag="blk_dev2_order0")

    # 黑名单地址
    base = ts(16, 16, 0, 0)
    u = old_user("BLKADDR")
    o0 = ev_order(EVENTS, base + timedelta(minutes=1), u, rng.choice(PRODUCTS), ADDR_BLACK, u["phone"],
                  amount="880.00", tag="blk_addr_order0")
    ev_order(EVENTS, base + timedelta(minutes=9), u, rng.choice(PRODUCTS), ADDR_BLACK, u["phone"],
             amount="680.00", tag="blk_addr_order1")
    ev_refund(EVENTS, base + timedelta(minutes=22), u, o0, "500.00", ADDR_BLACK, u["phone"],
              tag="blk_addr_refund0")

    # 种子黑名单 IP 198.51.100.88（与白名单冲突，黑优先）
    base = ts(17, 14, 0, 0)
    u = old_user("SHAREDIP", ip="198.51.100.88")
    ev_coupon(EVENTS, base + timedelta(minutes=2), u, "seed_ip_coupon", face="150.00")
    ev_order(EVENTS, base + timedelta(minutes=10), u, rng.choice(PRODUCTS), normal_address(7501), u["phone"],
             amount="320.00", tag="seed_ip_order")

    # 种子黑名单设备 DEV-BLK-001
    base = ts(18, 11, 0, 0)
    u = old_user("SEEDDEV", device_no="DEV-BLK-001")
    ev_login(EVENTS, base + timedelta(minutes=1), u, "seed_dev_login")
    ev_coupon(EVENTS, base + timedelta(minutes=6), u, "seed_dev_coupon", face="50.00")
    ev_order(EVENTS, base + timedelta(minutes=12), u, rng.choice(PRODUCTS), normal_address(7601), u["phone"],
             amount="260.00", tag="seed_dev_order")

    # 黑名单设备 DEV-BLK-003 上的过期券（40 天前）→ 改判恢复失败
    t = ts(40, 12, 0, 0)
    reg = NOW - timedelta(days=70)
    u = new_user("EXPCOUPON", device_no="DEV-BLK-003", reg=reg)
    ev_coupon(EVENTS, t, u, "expcoupon", face="150.00")


def scenario_grey():
    """灰名单生效与过期样本。"""
    # 灰名单账号 U-GREY-001：+30 分通过
    u = old_user("GREY-001")
    base = ts(9, 11, 0, 0)
    ev_login(EVENTS, base + timedelta(minutes=1), u)
    ev_coupon(EVENTS, base + timedelta(minutes=5), u, face="50.00")
    o = ev_order(EVENTS, base + timedelta(minutes=12), u, rng.choice(PRODUCTS), normal_address(8101), u["phone"],
                 amount="399.00")
    ev_pay(EVENTS, base + timedelta(minutes=14), u, o)
    ev_refund(EVENTS, base + timedelta(minutes=30), u, o, "299.00", normal_address(8101), u["phone"])

    # 灰名单手机号 13900001111：+30 分通过 / 叠加高额退款 55 分通过
    u = old_user("GREYPHONE", phone="13900001111")
    base = ts(10, 13, 0, 0)
    o = ev_order(EVENTS, base + timedelta(minutes=1), u, rng.choice(PRODUCTS), normal_address(8102),
                 "13900001111", amount="1200.00")
    ev_pay(EVENTS, base + timedelta(minutes=3), u, o)
    ev_refund(EVENTS, base + timedelta(minutes=20), u, o, "1200.00", normal_address(8102), "13900001111")

    # 新号代理 + 灰名单手机号 + 高额退款 = 30+30+25=85 拦截
    t = ts(8, 16, 0, 0)
    u = new_user("GREYNEW", ip="10.50.88.6", reg=t - timedelta(hours=5))
    o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), normal_address(8103), "13900001111", amount="1500.00")
    ev_refund(EVENTS, t + timedelta(minutes=12), u, o, "1500.00", normal_address(8103), "13900001111",
              tag="grey_new_refund")

    # 已过期灰名单 IP 203.0.113.55：不生效
    u = old_user("GREYEXP", days=100)
    base = ts(11, 10, 0, 0)
    u_ev = dict(u, ip="203.0.113.55")
    ev_login(EVENTS, base + timedelta(minutes=1), u_ev)
    ev_order(EVENTS, base + timedelta(minutes=6), u_ev, rng.choice(PRODUCTS), normal_address(8104), u["phone"],
             amount="259.00")


def scenario_vip():
    """白名单账号：即使命中规则也短路放行 0 分。"""
    u = old_user("VIP-0001", days=200)
    base = ts(5, 10, 0, 0)
    ev_login(EVENTS, base + timedelta(minutes=1), u)
    ev_login(EVENTS, base + timedelta(minutes=2), u)
    ev_coupon(EVENTS, base + timedelta(minutes=4), u, face="150.00")
    ev_coupon(EVENTS, base + timedelta(minutes=10), u, face="100.00")
    ev_coupon(EVENTS, base + timedelta(minutes=16), u, face="50.00")
    o = ev_order(EVENTS, base + timedelta(minutes=20), u, rng.choice(PRODUCTS), normal_address(8201), u["phone"],
                 amount="2500.00")
    ev_pay(EVENTS, base + timedelta(minutes=22), u, o)
    o2 = ev_order(EVENTS, base + timedelta(hours=2), u, rng.choice(PRODUCTS), normal_address(8202), u["phone"],
                  amount="699.00")
    ev_pay(EVENTS, base + timedelta(hours=2, minutes=3), u, o2)
    ev_refund(EVENTS, base + timedelta(hours=3), u, o, "2000.00", normal_address(8201), u["phone"])
    ev_login(EVENTS, ts(4, 9, 0, 0), u)


def scenario_shared_isp():
    """企业共享 Wi-Fi 下 12 个老账号正常活动。"""
    for i in range(12):
        u = old_user(f"SHAREWIFI-{i:02d}", days=120 + i * 10, ip="192.168.10.5")
        day = 2 + (i % 20)
        base = ts(day, 9 + (i % 8), 10 + (i % 40), 0)
        ev_login(EVENTS, base + timedelta(minutes=1), u)
        o = ev_order(EVENTS, base + timedelta(minutes=6), u, rng.choice(PRODUCTS), normal_address(8300 + i),
                     u["phone"])
        ev_pay(EVENTS, base + timedelta(minutes=9), u, o)


def scenario_targets():
    """4 个独立人审目标案件，用于人工处置各分支。"""
    # TP1 订单人审：设备聚集 35 + 新号代理 30 = 65
    base = ts(3, 10, 0, 0)
    dev = "DEV-TP1"
    users = [new_user(f"TP1-{k}", dev, "10.50.31.5", base - timedelta(hours=2, minutes=10 * k)) for k in range(3)]
    TARGET_BUYER["tp1"] = users[0]["buyer_no"]
    ev_order(EVENTS, base, users[0], rng.choice(PRODUCTS), normal_address(8001), users[0]["phone"],
             amount="299.00", tag="tp1_order")

    # TP2 领券人审：设备聚集 35 + 新号代理 30 = 65
    base = ts(2, 10, 0, 0)
    users = [new_user(f"TP2-{k}", "DEV-TP2", "10.50.32.5", base - timedelta(hours=2, minutes=10 * k)) for k in range(3)]
    TARGET_BUYER["tp2"] = users[0]["buyer_no"]
    ev_coupon(EVENTS, base, users[0], "tp2_coupon", face="50.00")

    # TD1 订单人审（后续人工拒绝）
    base = ts(2, 15, 0, 0)
    users = [new_user(f"TD1-{k}", "DEV-TD1", "10.50.33.5", base - timedelta(hours=2, minutes=10 * k)) for k in range(3)]
    TARGET_BUYER["td1"] = users[0]["buyer_no"]
    ev_order(EVENTS, base, users[0], rng.choice(PRODUCTS), normal_address(8003), users[0]["phone"],
             amount="1999.00", tag="td1_order")

    # TDB1 领券人审（后续人工拒绝并拉黑）
    base = ts(1, 11, 0, 0)
    users = [new_user(f"TDB1-{k}", "DEV-TDB1", "10.50.34.5", base - timedelta(hours=2, minutes=10 * k)) for k in range(3)]
    TARGET_BUYER["tdb1"] = users[0]["buyer_no"]
    ev_coupon(EVENTS, base, users[0], "tdb1_coupon", face="100.00")


def scenario_faults():
    """故障降级：3 类 fail-open 与 2 类 fail-closed。"""
    # 1) login timeout → fail-open
    u = old_user("FAULT-LOGIN1", days=150)
    ev_login(EVENTS, ts_ago(2, 10), u, "fault_login1", fault="timeout")
    # 2) coupon exception → fail-open
    u = old_user("FAULT-CPN", days=150)
    ev_coupon(EVENTS, ts_ago(3, 20), u, "fault_coupon", face="30.00", fault="exception")
    # 3) order_create timeout → fail-open
    u = old_user("FAULT-ORD", days=150)
    ev_order(EVENTS, ts_ago(4, 15), u, rng.choice(PRODUCTS), normal_address(8401), u["phone"],
             amount="599.00", tag="fault_order", fault="timeout")
    # 4) order_pay exception → fail-closed review
    u = old_user("FAULT-PAY", days=150)
    t = ts_ago(20, 0)
    o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), normal_address(8402), u["phone"], amount="1299.00")
    ev_pay(EVENTS, t + timedelta(minutes=3), u, o, tag="fault_pay", fault="exception")
    # 5) after_sale_apply timeout → fail-closed review
    u = old_user("FAULT-AFS1", days=150)
    t = ts_ago(26, 0)
    o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), normal_address(8403), u["phone"], amount="899.00")
    ev_pay(EVENTS, t + timedelta(minutes=2), u, o)
    ev_refund(EVENTS, t + timedelta(minutes=15), u, o, "600.00", normal_address(8403), u["phone"],
              tag="fault_refund1", fault="timeout")
    # 6) login exception → fail-open
    u = old_user("FAULT-LOGIN2", days=150)
    ev_login(EVENTS, ts_ago(28, 30), u, "fault_login2", fault="exception")
    # 7) coupon timeout → fail-open
    u = old_user("FAULT-CPN2", days=150)
    ev_coupon(EVENTS, ts_ago(30, 10), u, "fault_coupon2", face="20.00", fault="timeout")
    # 8) after_sale_apply exception → fail-closed review
    u = old_user("FAULT-AFS2", days=150)
    t = ts_ago(50, 0)
    o = ev_order(EVENTS, t, u, rng.choice(PRODUCTS), normal_address(8404), u["phone"], amount="1099.00")
    ev_pay(EVENTS, t + timedelta(minutes=2), u, o)
    ev_refund(EVENTS, t + timedelta(minutes=12), u, o, "800.00", normal_address(8404), u["phone"],
              tag="fault_refund2", fault="exception")


def scenario_normal_bulk(total):
    """填充正常消费人群，直到事件总数达到 total。"""
    idx = 1
    while len(EVENTS) < total:
        remaining = total - len(EVENTS)
        start = len(EVENTS)
        reg = NOW - timedelta(days=rng.randint(35, 720), hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
        code = f"N{idx:05d}"
        ip = rand_idc_ip() if rng.random() < 0.08 else rand_normal_ip()
        u = new_user(code, f"DEV-N{idx:05d}", ip, reg, next_phone())
        idx += 1
        addr = normal_address(idx)
        days = sorted(rng.sample(range(0, 29), k=rng.choice((1, 1, 2, 2, 3))), reverse=True)
        for d in days:
            if len(EVENTS) >= total:
                break
            if d == 0:
                hour = rng.randint(0, NOW.hour - 3) if NOW.hour >= 4 else 0
                minute = rng.randint(0, 30 if NOW.hour < 4 else 59)
            else:
                hour = rng.randint(8, 21)
                minute = rng.randint(0, 59)
            t = ts(d, hour, minute, rng.randint(0, 59))
            if t <= reg + timedelta(hours=2):
                continue
            if rng.random() < 0.85:
                ev_login(EVENTS, t, u)
            if rng.random() < 0.42:
                ev_coupon(EVENTS, t + timedelta(minutes=rng.randint(2, 10)), u)
            if rng.random() < 0.62:
                product = rng.choice(PRODUCTS)
                order_t = t + timedelta(minutes=rng.randint(6, 25))
                o = ev_order(EVENTS, order_t, u, product, addr, u["phone"])
                paid = False
                if rng.random() < 0.78:
                    ev_pay(EVENTS, order_t + timedelta(minutes=rng.randint(1, 8)), u, o)
                    paid = True
                if paid and rng.random() < 0.10:
                    refund = min(Decimal(str(product[2])), Decimal(str(rng.choice((39, 69, 99, 129, 199)))))
                    ev_refund(EVENTS, order_t + timedelta(minutes=rng.randint(30, 120)), u, o, money(refund),
                              addr, u["phone"])
        if len(EVENTS) > total:
            del EVENTS[start:]
            break
        if len(EVENTS) == start:
            # 极端情况下本用户未产出事件，直接补一条登录
            ev_login(EVENTS, ts(rng.randint(0, 29), rng.randint(8, 20), rng.randint(0, 59)),
                     u)
    # 若因回滚仍不足，补单条登录事件
    while len(EVENTS) < total:
        code = f"FILL{idx:05d}"
        idx += 1
        u = new_user(code, f"DEV-F{idx:05d}", None, NOW - timedelta(days=rng.randint(60, 700)))
        ev_login(EVENTS, ts(rng.randint(0, 29), rng.randint(8, 20), rng.randint(0, 59)), u)


# ---------------------------------------------------------------------------
# 直写买家 / 设备注册事实
# ---------------------------------------------------------------------------


def prepare_subjects():
    cfg = db_cfg()
    conn = pymysql.connect(host=cfg["host"], port=cfg["port"], user=cfg["user"], password=cfg["password"],
                           database=cfg["name"], charset="utf8mb4", autocommit=False)
    device_ids = {}
    try:
        with conn.cursor() as cur:
            for device_no, d in sorted(DEVICES.items()):
                cur.execute("""INSERT INTO devices(device_no,first_seen_at,last_seen_at) VALUES (%s,%s,%s)
                               ON DUPLICATE KEY UPDATE first_seen_at=LEAST(first_seen_at,VALUES(first_seen_at)),
                               last_seen_at=GREATEST(last_seen_at,VALUES(last_seen_at))""",
                            (device_no, d["first"] - timedelta(hours=8), d["last"] - timedelta(hours=8)))
            cur.execute("SELECT id, device_no FROM devices")
            device_ids = {row[1]: row[0] for row in cur.fetchall()}
            for buyer_no, b in sorted(BUYERS.items()):
                cur.execute("""INSERT INTO buyers(buyer_no,account_name,phone,reg_time,reg_ip,device_id)
                               VALUES (%s,%s,%s,%s,%s,%s)""",
                            (buyer_no, b["account_name"], b["phone"], b["reg_time"] - timedelta(hours=8),
                             b["reg_ip"], device_ids[b["device_no"]]))
        conn.commit()
        print(f"注册事实写入完成：买家 {len(BUYERS)}，设备 {len(DEVICES)}", flush=True)
    except pymysql.MySQLError as exc:
        conn.rollback()
        raise RuntimeError(f"写入买家/设备失败：{exc}") from None
    finally:
        conn.close()


def db_cfg():
    return {
        "host": os.environ.get("DB_HOST", "127.0.0.1"),
        "port": int(os.environ.get("DB_PORT", "3306")),
        "name": os.environ.get("DB_NAME", "risk_control"),
        "user": os.environ.get("DB_USER", ""),
        "password": os.environ.get("DB_PASSWORD", ""),
    }


# ---------------------------------------------------------------------------
# 前置策略：补齐缺失规则、预置扩展名单
# ---------------------------------------------------------------------------

PRESEED_LISTS = [
    ("black", "user", "U-FRAUD-888", "历史黑产账号，批量注册领券", None),
    ("black", "phone", "13800138000", "黑产收货手机号，关联多起退款欺诈", None),
    ("black", "ip", "203.0.113.66", "黑产代理出口 IP", None),
    ("black", "device", "DEV-BLK-002", "批量注册改机设备", None),
    ("black", "device", "DEV-BLK-003", "历史羊毛设备，用于验证过期券恢复失败", None),
    ("black", "address", ADDR_BLACK, "虚假收货地址，多账号退款聚集", None),
    ("grey", "user", "U-GREY-001", "灰名单观察账号，近期登录地异常", None),
]

MISSING_RULES = [
    dict(rule_code="R-AFS-ADDR", rule_name="同地址多账号退款", event_type="after_sale_apply",
         conditions={"groups": [{"logic": "AND", "conditions": [
             {"feature": "same_address_refund_users_30d", "op": ">=", "value": 3}]}]},
         score=45, change_reason="补齐初始化预置规则：同地址多账号退款", verify_method="simulation"),
    dict(rule_code="R-AFS-HIGH", rule_name="近七天高额退款", event_type="after_sale_apply",
         conditions={"groups": [{"logic": "AND", "conditions": [
             {"feature": "same_user_high_value_refund_cnt_7d", "op": ">=", "value": 1}]}]},
         score=25, change_reason="补齐初始化预置规则：近七天高额退款", verify_method="simulation"),
]


def preseed(api, strat):
    rules = api.call("GET", "rules?page=1&page_size=100", token=strat)["data"]["list"]
    existing = {r["rule_code"]: r for r in rules}
    for payload in MISSING_RULES:
        if payload["rule_code"] not in existing:
            api.call("POST", "rules", payload, token=strat)
            print(f"补齐规则 {payload['rule_code']}", flush=True)
    lists = api.call("GET", "lists?page=1&page_size=100", token=strat)["data"]["list"]
    active = {(r["list_type"], r["dimension"], r["value"]) for r in lists if r["effective_status"] == "active"}
    for list_type, dim, value, reason, expire in PRESEED_LISTS:
        if (list_type, dim, value) in active:
            continue
        body = {"list_type": list_type, "dimension": dim, "value": value, "reason": reason}
        if expire:
            body["expire_at"] = expire
        api.call("POST", "lists", body, token=strat, allow=(20004,))
    print("前置策略与名单准备完成", flush=True)


# ---------------------------------------------------------------------------
# 认证、事件接入
# ---------------------------------------------------------------------------


def finalize_events(total):
    EVENTS.sort(key=lambda e: (e["t"], len(EVENTS)))
    # 稳定排序后按序号生成 event_no 与 event_time
    tags = {}
    date_part = NOW.strftime("%Y%m%d")
    for i, e in enumerate(EVENTS, 1):
        payload = e["payload"]
        payload["event_no"] = f"SIM-{date_part}-{i:05d}"
        payload["event_time"] = fmt_bj(e["t"])
        if e["tag"]:
            if e["tag"] in tags:
                raise RuntimeError("tag 重复：" + e["tag"])
            tags[e["tag"]] = payload["event_no"]
    assert len(EVENTS) == total, len(EVENTS)
    return tags


def submit_events(api, admin, tags, total):
    results = {}
    started = time.time()
    for i, e in enumerate(EVENTS, 1):
        payload = e["payload"]
        data = api.call("POST", "events/ingest", payload, token=admin)["data"]
        results[payload["event_no"]] = data
        if i % 500 == 0 or i == total:
            print(f"事件接入 {i}/{total} 用时 {time.time() - started:.1f}s", flush=True)
    tagged = {tag: results[event_no] for tag, event_no in tags.items()}
    return tagged


# ---------------------------------------------------------------------------
# 审核 / 策略 / 名单操作
# ---------------------------------------------------------------------------


class Workflow:
    def __init__(self, api, tokens, tagged):
        self.api = api
        self.tk = tokens
        self.tagged = tagged
        self.log = []

    def tok(self, who):
        return self.tk[who]

    def case_of(self, tag, expect_decision=None, expect_source=None):
        data = self.tagged.get(tag)
        if not data or not data.get("case_no"):
            raise RuntimeError(f"目标事件 {tag} 未生成案件：{data}")
        if expect_decision and data.get("decision") != expect_decision:
            raise RuntimeError(f"目标事件 {tag} 判定应为 {expect_decision}，实际 {data.get('decision')} 分数 {data.get('risk_score')}")
        if expect_source and not data["case_no"]:
            raise RuntimeError(f"目标事件 {tag} 缺少案件")
        return data["case_no"]

    def detail(self, case_no):
        return self.api.call("GET", f"cases/{case_no}", token=self.tok("a"))["data"]

    def current_round(self, case_no):
        return self.detail(case_no)["case"]["current_round"]

    def claim(self, case_no, who):
        rc = self.current_round(case_no)
        self.api.call("POST", f"cases/{case_no}/claim", {"round_no": rc}, token=self.tok(who))
        self.log.append(f"认领 {case_no} r{rc} by {who}")

    def release(self, case_no, who, reason="临时调整分工，转交复核"):
        rc = self.current_round(case_no)
        self.api.call("POST", f"cases/{case_no}/release",
                      {"round_no": rc, "release_reason": reason}, token=self.tok(who))
        self.log.append(f"释放 {case_no} r{rc} by {who}")

    def dispose(self, case_no, who, conclusion, reason, targets=None):
        rc = self.current_round(case_no)
        body = {"round_no": rc, "conclusion": conclusion, "reason": reason}
        if targets:
            body["blacklist_targets"] = [{"dimension": d, "value": v} for d, v in targets]
        data = self.api.call("POST", f"cases/{case_no}/dispose", body, token=self.tok(who))["data"]
        self.log.append(f"处置 {case_no} r{rc} {conclusion} by {who}")
        return data

    def reopen(self, case_no, who, reason):
        rc = self.current_round(case_no)
        self.api.call("POST", f"cases/{case_no}/reopen", {"round_no": rc, "reason": reason}, token=self.tok(who))
        self.log.append(f"重开 {case_no} r{rc} by {who}")

    def reverse(self, case_no, who, conclusion, reason):
        rc = self.current_round(case_no)
        data = self.api.call("POST", f"cases/{case_no}/reverse",
                             {"round_no": rc, "conclusion": conclusion, "reason": reason},
                             token=self.tok(who))["data"]
        self.log.append(f"改判 {case_no} r{rc} {conclusion} by {who}")
        return data

    def confirm(self, case_no, who, decision_map):
        detail = self.detail(case_no)
        conf = detail.get("pending_blacklist_confirm")
        if not conf or not conf.get("items"):
            raise RuntimeError(f"案件 {case_no} 没有待确认黑名单")
        items = []
        for it in conf["items"]:
            key = (it["dimension"], it["value"])
            if key not in decision_map:
                raise RuntimeError(f"未指定黑名单确认决策 {key}")
            items.append({"list_entry_id": it["list_entry_id"], "decision": decision_map[key]})
        self.api.call("POST", f"cases/{case_no}/blacklist-confirm",
                      {"confirm_batch_id": conf["confirm_batch_id"], "items": items}, token=self.tok(who))
        self.log.append(f"黑名单确认 {case_no} {decision_map} by {who}")

    def archive(self, case_no, who, reason="处置完成归档"):
        rc = self.current_round(case_no)
        self.api.call("POST", f"cases/{case_no}/archive", {"round_no": rc, "reason": reason}, token=self.tok(who))
        self.log.append(f"归档 {case_no} r{rc} by {who}")


def run_case_workflow(wf):
    # --- 人审目标案件 ---
    c = wf.case_of("tp1_order", "review")
    wf.claim(c, "a")
    wf.release(c, "a")
    wf.claim(c, "b")
    r = wf.dispose(c, "b", "manual_pass", "核实为正常用户活动，恢复订单")
    assert any(i["result"] == "recovered" for i in r["biz_restore"]), r
    wf.archive(c, "b")

    c = wf.case_of("tp2_coupon", "review")
    wf.claim(c, "a")
    r = wf.dispose(c, "a", "manual_pass", "核实为正常领券，恢复优惠券")
    assert r["biz_restore"], r
    wf.archive(c, "a")

    c = wf.case_of("td1_order", "review")
    wf.claim(c, "a")
    wf.dispose(c, "a", "manual_reject", "确认存在套现风险，维持拦截")
    wf.archive(c, "a")

    c = wf.case_of("tdb1_coupon", "review")
    wf.claim(c, "a")
    wf.dispose(c, "a", "manual_reject_blacklist", "团伙领券证据确凿，拦截并拉黑",
               targets=[("user", TARGET_BUYER["tdb1"]), ("device", "DEV-TDB1")])
    wf.archive(c, "a")

    c = wf.case_of("ring1_tp3_refund", "review")
    wf.claim(c, "a")
    r = wf.dispose(c, "a", "manual_pass", "核实为真实售后，恢复退款申请")
    assert r["biz_restore"], r
    wf.archive(c, "a")

    c = wf.case_of("ring1_r2_refund1", "review")
    assert "review" == wf.tagged["ring1_r2_refund2"]["decision"]
    wf.claim(c, "a")
    wf.dispose(c, "a", "manual_reject", "同一订单重复申请退款，维持拦截")
    wf.archive(c, "a")

    c = wf.case_of("ring1_r5_refund", "reject")
    wf.reopen(c, "a", "复核认为家庭共用地址存在误判可能，申请重审")
    wf.claim(c, "b")
    r = wf.reverse(c, "b", "manual_pass", "核查为家庭共用地址，改判放行并恢复")
    assert r["recovery_batch"] and r["recovery_batch"]["status"] == "success", r
    wf.archive(c, "b")

    # --- 领券团伙案件 ---
    c = wf.case_of("farm0_c3", "reject")
    wf.reopen(c, "a", "用户申诉为正常领券活动，转复核")
    wf.claim(c, "b")
    r = wf.reverse(c, "b", "manual_pass", "核查为优惠活动漏判，改判放行")
    assert r["recovery_batch"]["status"] == "success", r
    wf.archive(c, "b")

    c = wf.case_of("farm1_c1", "review")
    wf.claim(c, "a")  # 留待审核

    c = wf.case_of("farm2_c1", "review")
    wf.claim(c, "b")  # 留待审核

    c = wf.case_of("farm3_c4", "reject")
    wf.reopen(c, "a", "用户提交申诉材料，申请重新复核")
    wf.claim(c, "b")
    r = wf.reverse(c, "b", "manual_reject", "复核后维持拦截，账号确属批量领券")
    assert r["recovery_batch"] is None
    wf.archive(c, "b")

    c = wf.case_of("farm4_c3", "reject")
    wf.reopen(c, "a", "申诉称设备为家庭共用，待重新审核")  # 留待认领

    c = wf.case_of("farm5_login0", "review")
    wf.claim(c, "a")
    r = wf.dispose(c, "a", "manual_pass", "核实为本人设备登录，放行")
    assert any(i["object_type"] == "login" and i["result"] == "recovered" for i in r["biz_restore"]), r
    wf.archive(c, "a")

    c = wf.case_of("farm6_order", "review")
    wf.claim(c, "a")
    r = wf.dispose(c, "a", "manual_pass", "核实为正常下单，恢复订单")
    assert any(i["object_type"] == "order" and i["result"] == "recovered" for i in r["biz_restore"]), r
    wf.archive(c, "a")

    c = wf.case_of("farm7_c1", "review")
    wf.claim(c, "b")
    wf.dispose(c, "b", "manual_reject", "确认羊毛党批量领券，维持拦截")
    wf.archive(c, "b")

    c = wf.case_of("farm8_login0", "review")
    wf.claim(c, "a")
    wf.dispose(c, "a", "manual_reject_blacklist", "确认黑产设备登录，拦截并拉黑账号、设备与 IP",
               targets=[("user", "U-FARM8-B0"), ("device", "DEV-FARM-08"), ("ip", "10.50.28.2")])
    wf.archive(c, "a")

    c = wf.case_of("farm9_c1", "review")
    wf.claim(c, "a")
    r = wf.dispose(c, "a", "manual_pass", "核实为活动正常领券，恢复优惠券")
    assert r["biz_restore"], r
    wf.archive(c, "a")

    # --- 连续拦截 20 案 ---
    c = wf.case_of("rj20_0", "reject")
    wf.reopen(c, "a", "黑名单 IP 可能为公共出口，申请复核")
    wf.claim(c, "b")  # 重开后的审核中

    c = wf.case_of("rj20_1", "reject")
    wf.reopen(c, "a", "用户反馈 IP 为公共代理，待重新审核")  # 重开后待认领

    for i in range(2, 7):
        c = wf.case_of(f"rj20_{i}", "reject")
        wf.archive(c, "a", "确认拦截无误，直接归档")

    # --- 黑名单关联改判与恢复 ---
    c = wf.case_of("blk_user_login0", "reject")
    wf.reopen(c, "a", "账号持有人申诉被盗用，申请复核")
    wf.claim(c, "b")
    r = wf.reverse(c, "b", "manual_pass", "核查为账号被盗用，改判放行")
    assert r["blacklist_confirm"] and r["blacklist_confirm"]["items"], r
    wf.confirm(c, "b", {("user", "U-FRAUD-888"): "keep"})
    wf.archive(c, "b")

    c = wf.case_of("blk_dev2_coupon0", "reject")
    wf.reopen(c, "a", "设备为二手购入，前机主行为不应归责，申请复核")
    wf.claim(c, "b")
    r = wf.reverse(c, "b", "manual_pass", "核实为二手设备，改判放行并移出黑名单")
    assert r["blacklist_confirm"] and r["blacklist_confirm"]["items"], r
    wf.confirm(c, "b", {("device", "DEV-BLK-002"): "remove"})
    wf.archive(c, "b")

    c = wf.case_of("blk_dev2_login1", "reject")
    wf.reopen(c, "a", "同一设备已核实为正常用户，申请复核")
    wf.claim(c, "b")
    r = wf.reverse(c, "b", "manual_pass", "设备已移出黑名单，改判放行")
    assert not (r["blacklist_confirm"] and r["blacklist_confirm"]["items"]), r
    wf.archive(c, "b")

    c = wf.case_of("blk_ip_login0", "reject")
    wf.reopen(c, "a", "公司出口 IP 被误判，申请复核")
    wf.claim(c, "b")
    r = wf.reverse(c, "b", "manual_pass", "核实为企业出口 IP，改判放行")
    assert r["blacklist_confirm"] and r["blacklist_confirm"]["items"], r
    wf.confirm(c, "b", {("ip", "203.0.113.66"): "keep"})
    wf.archive(c, "b")

    c = wf.case_of("blk_phone_order0", "reject")
    wf.reopen(c, "a", "收货手机号已更换机主，申请复核")
    wf.claim(c, "b")
    r = wf.reverse(c, "b", "manual_pass", "核实为正常订单，恢复订单")
    assert r["recovery_batch"] and r["recovery_batch"]["status"] == "success", r
    assert r["blacklist_confirm"] and r["blacklist_confirm"]["items"], r
    wf.confirm(c, "b", {("phone", "13800138000"): "keep"})
    wf.archive(c, "b")

    c = wf.case_of("expcoupon", "reject")
    wf.reopen(c, "a", "用户申诉历史领券被误拦，申请复核")
    wf.claim(c, "b")
    r = wf.reverse(c, "b", "manual_pass", "改判放行，但优惠券已过期无法恢复")
    assert r["recovery_batch"]["status"] == "failed", r
    assert r["recovery_batch"]["items"][0]["result"] == "failed", r
    assert r["blacklist_confirm"] and r["blacklist_confirm"]["items"], r
    wf.confirm(c, "b", {("device", "DEV-BLK-003"): "keep"})
    wf.archive(c, "b", "已归档：券过期无法恢复，线下已补偿")

    return wf.log


def run_strategy_ops(api, tokens):
    strat = tokens["s"]
    # 规则编辑（v1→v2→v3）
    rules = api.call("GET", "rules?page=1&page_size=100", token=strat)["data"]["list"]
    by_code = {r["rule_code"]: r for r in rules}
    r = by_code["R-CPN-001"]
    detail = api.call("GET", f"rules/{r['rule_id']}", token=strat)["data"]
    api.call("PUT", f"rules/{r['rule_id']}", {
        "version": detail["version"], "rule_name": detail["rule_name"], "event_type": detail["event_type"],
        "conditions": detail["conditions"], "score": 40,
        "change_reason": "大促期间提高同设备高频领券风险权重", "verify_method": "replay"}, token=strat)
    detail = api.call("GET", f"rules/{r['rule_id']}", token=strat)["data"]
    api.call("PUT", f"rules/{r['rule_id']}", {
        "version": detail["version"], "rule_name": detail["rule_name"], "event_type": detail["event_type"],
        "conditions": detail["conditions"], "score": 35,
        "change_reason": "大促结束恢复原风险权重", "verify_method": "simulation"}, token=strat)

    # 规则启停（停用→启用）
    r = by_code["R-NET-001"]
    api.call("POST", f"rules/{r['rule_id']}/toggle",
             {"enabled": False, "change_reason": "灰度验证临时停用新号代理规则", "verify_method": "simulation"}, token=strat)
    api.call("POST", f"rules/{r['rule_id']}/toggle",
             {"enabled": True, "change_reason": "灰度验证完成恢复启用", "verify_method": "replay"}, token=strat)

    # 新建规则（两组 OR 条件），再停用再启用
    new_rule = api.call("POST", "rules", {
        "rule_code": "R-SIM-001", "rule_name": "同设备高频下单或新号代理下单", "event_type": "order_create",
        "conditions": {"groups": [
            {"logic": "AND", "conditions": [{"feature": "same_device_order_cnt_1h", "op": ">=", "value": 5}]},
            {"logic": "AND", "conditions": [{"feature": "user_reg_age_hours", "op": "<", "value": 24},
                                            {"feature": "is_proxy_or_idc_ip", "op": "==", "value": True}]}]},
        "score": 20, "change_reason": "补充大促期间高频下单设备识别规则", "verify_method": "simulation"}, token=strat)["data"]
    rid = new_rule["rule_id"]
    api.call("POST", f"rules/{rid}/toggle",
             {"enabled": False, "change_reason": "规则命中率过高，先停用观察", "verify_method": "experience"}, token=strat)
    api.call("POST", f"rules/{rid}/toggle",
             {"enabled": True, "change_reason": "调整完成恢复启用", "verify_method": "simulation"}, token=strat)

    # 阈值调整（60/80 → 65/85 → 60/80）
    th = api.call("GET", "thresholds", token=strat)["data"]
    api.call("PUT", "thresholds", {
        "version": th["version"], "review_threshold": 65, "reject_threshold": 85,
        "change_reason": "大促前临时上调阈值观察误杀率", "verify_method": "simulation"}, token=strat)
    th = api.call("GET", "thresholds", token=strat)["data"]
    api.call("PUT", "thresholds", {
        "version": th["version"], "review_threshold": 60, "reject_threshold": 80,
        "change_reason": "大促结束恢复默认阈值", "verify_method": "replay"}, token=strat)
    return "策略操作完成：规则版本、启停、新建、阈值调整"


def run_list_ops(api, tokens):
    strat = tokens["s"]

    # 重新激活已移出的黑名单设备 DEV-BLK-002
    res = api.call("POST", "lists", {"list_type": "black", "dimension": "device", "value": "DEV-BLK-002",
                                     "reason": "复核改判移出后再次出现异常注册，重新拉黑"}, token=strat)["data"]
    assert res["reactivated"] is True, res

    # 新建并移出黑名单 IP（产生 list_entry 维度 blacklist_remove 审计）
    created = api.call("POST", "lists", {"list_type": "black", "dimension": "ip", "value": "203.0.113.77",
                                         "reason": "批量扫描接口的代理出口 IP"}, token=strat)["data"]["list_entry"]
    api.call("POST", f"lists/{created['id']}/remove", {"remove_reason": "核实为共用的企业出口，移出黑名单"},
             token=strat)

    # 更新灰名单观察期
    lists = api.call("GET", "lists?list_type=grey&page=1&page_size=100", token=strat)["data"]["list"]
    grey = next(x for x in lists if x["value"] == "U-GREY-001")
    api.call("PUT", f"lists/{grey['id']}", {"reason": "观察期内仍有异地登录，延长观察期", "expire_at": "2027-02-28"},
             token=strat)

    # CSV 批量导入（覆盖黑白灰与五个维度）
    header = "名单类型,维度,值,原因,到期日\r\n"
    rows = [
        "黑名单,设备,DEV-IMP-001,批量导入黑产设备,",
        "黑名单,IP,203.0.113.210,批量导入代理 IP,",
        "黑名单,手机号,13800139001,批量导入黑产手机号,",
        "黑名单,账号,U-IMP-BLACK01,批量导入黑产账号,",
        "黑名单,地址,广东省深圳市宝安区新安街道创业二路1号,批量导入黑产收货地址,",
        "白名单,账号,U-IMP-VIP01,批量导入内部测试白名单,",
        "白名单,IP,10.10.99.88,批量导入企业出口白名单,",
        "灰名单,手机号,13900139002,批量导入观察手机号,2027-01-15",
        "灰名单,IP,203.0.113.211,批量导入观察 IP,2027-01-20",
        "灰名单,设备,DEV-IMP-GREY01,批量导入观察设备,2027-02-01",
        "灰名单,账号,U-IMP-GREY01,批量导入观察账号,2027-01-10",
        "黑名单,设备,DEV-IMP-002,门店反馈批量黄牛设备,",
    ]
    csv_bytes = (header + "\r\n".join(rows) + "\r\n").encode("utf-8-sig")
    raw, ctype = multipart("file", "list-import-20261222.csv", csv_bytes, "text/csv")
    res = api.call("POST", "lists/import", raw=raw, content_type=ctype, token=strat)["data"]
    assert res["imported_count"] == 12, res

    # XLSX 批量导入
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["名单类型", "维度", "值", "原因", "到期日"])
    ws.append(["灰名单", "手机号", "13900139003", "批量导入观察手机号二", "2027-02-10"])
    ws.append(["白名单", "账号", "U-IMP-VIP02", "批量导入白名单账号", ""])
    ws.append(["黑名单", "IP", "203.0.113.212", "批量导入代理 IP 二", ""])
    ws.append(["灰名单", "设备", "DEV-IMP-GREY02", "批量导入观察设备二", "2027-02-15"])
    ws.append(["黑名单", "账号", "U-IMP-BLACK02", "批量导入黑产账号二", ""])
    buf = io.BytesIO()
    wb.save(buf)
    raw, ctype = multipart("file", "list-import-20261222.xlsx", buf.getvalue(),
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    res = api.call("POST", "lists/import", raw=raw, content_type=ctype, token=strat)["data"]
    assert res["imported_count"] == 5, res
    return "名单操作完成：重激活、移出、更新、CSV 导入 12 条、XLSX 导入 5 条"


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def check_cover(api, tokens, tagged):
    """打印覆盖情况并校验关键场景。"""
    admin = tokens["adm"]
    strat = tokens["s"]
    counts = {}
    for tag, data in tagged.items():
        key = (data["decision"], data.get("fault_type", "none"))
        counts[key] = counts.get(key, 0) + 1
    print("目标事件判定分布：", counts, flush=True)
    for tag, expect in (("farm0_c1", "review"), ("farm0_c3", "reject"), ("farm1_c3", "reject"),
                        ("rv20_0", "review"), ("rv20_19", "review"), ("rj20_0", "reject"), ("rj20_19", "reject"),
                        ("ring1_tp3_refund", "review"), ("ring1_r5_refund", "reject"),
                        ("graph_refund_0", "pass"), ("graph_refund_2", "review"), ("graph_refund_24", "review"),
                        ("blk_user_login0", "reject"), ("expcoupon", "reject"),
                        ("seed_ip_coupon", "reject"), ("grey_new_refund", "reject")):
        got = tagged[tag]["decision"]
        if got != expect:
            raise RuntimeError(f"覆盖校验失败 {tag} 期望 {expect} 实际 {got} 分数 {tagged[tag].get('risk_score')}")
    for tag, expect in (("fault_login1", "pass"), ("fault_coupon", "pass"), ("fault_order", "pass"),
                        ("fault_pay", "review"), ("fault_refund1", "review"), ("fault_refund2", "review")):
        if tagged[tag]["decision"] != expect or tagged[tag]["fault_type"] == "none":
            raise RuntimeError(f"故障场景校验失败 {tag}: {tagged[tag]}")
    # 接口级核对
    dash = api.call("GET", "dashboard/overview?time_range=30d", token=admin)["data"]
    print("大盘 30d 指标：", json.dumps(dash["metrics"], ensure_ascii=False), flush=True)
    degrade = api.call("GET", "dashboard/degrade?time_range=7d", token=admin)["data"]
    print("降级监控 7d 记录数：", degrade["total"], "fail-open 数：", degrade["degrade_pass_count"], flush=True)
    audit = api.call("GET", "audit-logs/verify", token=admin)["data"]
    print("审计链校验：", audit, flush=True)
    assert audit["valid"] is True, audit
    return dash, degrade, audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=int, default=int(os.environ.get("DEMO_API_PORT", "8011")))
    parser.add_argument("--total", type=int, default=5000)
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()

    started = time.time()
    scenario_farms()
    scenario_review20()
    scenario_reject20()
    scenario_ring1()
    scenario_rings()
    scenario_graph_ring()
    scenario_blacklist_hits()
    scenario_grey()
    scenario_vip()
    scenario_shared_isp()
    scenario_targets()
    scenario_faults()
    print(f"场景事件 {len(EVENTS)} 条，开始填充正常人群", flush=True)
    scenario_normal_bulk(args.total)
    tags = finalize_events(args.total)
    decision_counts = {}
    print(f"事件规划完成：{len(EVENTS)} 条，带标签目标 {len(tags)} 个，买家 {len(BUYERS)}，设备 {len(DEVICES)}", flush=True)
    if args.plan_only:
        return

    api = Api(args.api_port)
    tokens = {
        "adm": api.login("admin_a"),
        "s": api.login("strategist_a"),
        "a": api.login("reviewer_a"),
        "b": api.login("reviewer_b"),
    }
    preseed(api, tokens["s"])
    prepare_subjects()
    tagged = submit_events(api, tokens["adm"], tags, args.total)
    wf = Workflow(api, tokens, tagged)
    run_case_workflow(wf)
    print(f"审核流转完成：{len(wf.log)} 个动作", flush=True)
    print(run_strategy_ops(api, tokens), flush=True)
    print(run_list_ops(api, tokens), flush=True)
    dash, degrade, audit = check_cover(api, tokens, tagged)
    print(f"全部完成，用时 {time.time() - started:.1f}s", flush=True)


if __name__ == "__main__":
    main()