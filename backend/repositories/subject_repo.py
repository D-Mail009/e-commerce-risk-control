from ipaddress import IPv4Address

from core.database import execute, execute_insert, query_all, query_one


def ensure_device(conn, device_no, event_time):
    execute(conn, """INSERT INTO devices(device_no,first_seen_at,last_seen_at) VALUES (%s,%s,%s)
        ON DUPLICATE KEY UPDATE last_seen_at=GREATEST(last_seen_at,%s)""",
        (device_no, event_time, event_time, event_time))
    return query_one(conn, """SELECT id, device_no, first_seen_at, last_seen_at FROM devices
        WHERE device_no=%s FOR UPDATE""", (device_no,))


def latest_login_city(conn, buyer_id, event_time, current_event_id):
    last = query_one(conn, """SELECT ip FROM login_history WHERE buyer_id=%s
        AND (login_time<%s OR (login_time=%s AND source_event_id<%s))
        AND (source_event_id IS NULL OR source_event_id<>%s)
        ORDER BY login_time DESC,source_event_id DESC,id DESC LIMIT 1""",
        (buyer_id, event_time, event_time, current_event_id, current_event_id))
    if last:
        geo = find_ip_geo(conn, int(IPv4Address(last["ip"])))
        if geo and geo["city"] != "未知":
            return geo["city"]


def find_buyer_by_no(conn, buyer_no):
    return query_one(conn, """
        SELECT id, buyer_no, account_name, phone, reg_ip, device_id, reg_time FROM buyers WHERE buyer_no = %s
        LIMIT 1""",
        (buyer_no,))


def find_buyer_by_id_for_update(conn, buyer_id):
    return query_one(conn, """
        SELECT id, buyer_no FROM buyers WHERE id = %s FOR UPDATE""",
        (buyer_id,))


def find_device_by_no(conn, device_no):
    return query_one(conn, """
        SELECT id, device_no, first_seen_at, last_seen_at FROM devices WHERE device_no = %s LIMIT 1""",
        (device_no,))


def find_ip_geo(conn, ip_int):
    return query_one(conn, """
        SELECT id, ip_start, ip_end, prefix_len, province, city, ip_type FROM ip_geo_dict WHERE ip_start <=
        %s AND ip_end >= %s ORDER BY prefix_len DESC, id ASC LIMIT 1""",
        (ip_int, ip_int))


def insert_login_history(conn, buyer_id, event_id, device_id, ip, login_time):
    return execute_insert(conn, """
        INSERT IGNORE INTO login_history (buyer_id, source_event_id, device_id, ip, login_time) VALUES (%s,
        %s, %s, %s, %s)""",
        (buyer_id, event_id, device_id, ip, login_time))


def buyer_profile(conn, buyer_id):
    return query_one(conn, """SELECT b.id AS buyer_id,b.buyer_no,b.account_name,b.phone,b.reg_time,b.reg_ip,
        b.device_id AS register_device_id,d.device_no AS register_device_no FROM buyers b
        LEFT JOIN devices d ON d.id=b.device_id WHERE b.id=%s""", (buyer_id,))


def count_buyer_recent_events(conn, buyer_id):
    return query_one(conn, """SELECT COUNT(*) AS recent_event_cnt_1h,
        COUNT(IF(decision='reject',1,NULL)) AS recent_reject_cnt_1h FROM risk_event
        WHERE user_id=%s AND decision IS NOT NULL AND event_time>UTC_TIMESTAMP(3)-INTERVAL 1 HOUR
        AND event_time<=UTC_TIMESTAMP(3)""", (buyer_id,))


def query_one_hop_relations(conn, buyer_id):
    # 每维只读中心拥有的值。注册参与关联与排序，不增加行为计数。
    center = query_all(conn, """SELECT d.device_no AS device,e.ip,e.phone,e.address,e.event_time AS moment,e.id
        FROM risk_event e JOIN devices d ON d.id=e.device_id WHERE e.user_id=%s
        UNION ALL SELECT d.device_no,b.reg_ip,NULL,NULL,b.reg_time,NULL FROM buyers b
        LEFT JOIN devices d ON d.id=b.device_id WHERE b.id=%s""", (buyer_id, buyer_id))
    related = []
    for dim, column, registration in (("device", "device_id", "device_id"), ("ip", "ip", "reg_ip"),
                                      ("address", "address", None), ("phone", "phone", None)):
        values = tuple({r[dim] for r in center if r[dim]})
        if not values:
            continue
        if dim == "device":
            devices = query_all(conn, "SELECT id,device_no FROM devices WHERE device_no IN %s", (values,))
            mapping = {d["id"]: d["device_no"] for d in devices}
            values = tuple(mapping)
        facts = f"""SELECT user_id AS uid,{column} AS val,event_time AS moment,id AS eid
            FROM risk_event WHERE {column} IN %s AND user_id<>%s"""
        args = [values, buyer_id]
        if registration:
            facts += f""" UNION ALL SELECT id,{registration},reg_time,NULL FROM buyers
                WHERE {registration} IN %s AND id<>%s"""
            args *= 2
        rows = query_all(conn, "WITH facts AS (" + facts + """), ranked AS (
            SELECT uid,val,moment AS last_event_time,COUNT(eid) OVER (PARTITION BY uid) AS relation_count,
            ROW_NUMBER() OVER (PARTITION BY uid ORDER BY moment DESC,eid DESC) AS rn FROM facts)
            SELECT b.buyer_no,r.val,r.last_event_time,r.relation_count FROM ranked r
            JOIN buyers b ON b.id=r.uid WHERE rn=1""", args)
        for row in rows:
            row["dimension"] = dim
            if dim == "device":
                row["val"] = mapping[row["val"]]
            related.append(row)
    return center, related


def device_number(conn, device_id):
    return query_one(conn, "SELECT device_no FROM devices WHERE id=%s", (device_id,))["device_no"]
