from ipaddress import IPv4Address

from core.database import execute, execute_insert, query_one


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
