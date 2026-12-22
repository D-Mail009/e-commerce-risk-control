from core.database import execute, execute_insert, query_all, query_one

_FIELDS = """id,rule_code,rule_name,event_type,score,enabled,version,created_by,updated_by,
             created_at,updated_at"""
_THRESHOLD = """SELECT t.id,t.review_threshold,t.reject_threshold,t.version,t.change_reason,
                t.verify_method,t.pending_case_baseline,t.updated_by,u.display_name AS updated_by_name,
                t.updated_at FROM threshold_config t LEFT JOIN users u ON u.id=t.updated_by WHERE t.id=1"""


def list_enabled_rules(conn, event_type):
    return query_all(conn, """
        SELECT r.id,r.rule_code,r.rule_name,r.event_type,r.conditions_json,r.score,r.enabled,
               r.version,v.id AS rule_version_id
        FROM risk_rule r JOIN rule_version v ON v.rule_id=r.id AND v.version=r.version
        WHERE r.enabled=1 AND r.event_type IN ('all',%s) ORDER BY r.score DESC,r.id""", (event_type,))


def list_all_rules(conn, filters, page, page_size):
    where = " FROM risk_rule WHERE 1=1"
    args = []
    if filters.get("keyword"):
        where += " AND (rule_code LIKE %s OR rule_name LIKE %s)"
        args.extend(["%" + filters["keyword"] + "%"] * 2)
    for key in ("event_type", "enabled"):
        if filters.get(key) is not None:
            where += " AND " + key + "=%s"
            args.append(filters[key])
    total = query_one(conn, "SELECT COUNT(*) AS total" + where, args)["total"]
    rows = query_all(conn, "SELECT " + _FIELDS + where + " ORDER BY enabled DESC,score DESC,id LIMIT %s OFFSET %s",
                     [*args, page_size, (page - 1) * page_size])
    return rows, total


def get_rule_by_id(conn, rule_id):
    return query_one(conn, """SELECT r.*,v.id AS rule_version_id FROM risk_rule r
        LEFT JOIN rule_version v ON v.rule_id=r.id AND v.version=r.version WHERE r.id=%s""", (rule_id,))


def get_rule_by_code(conn, rule_code):
    return query_one(conn, "SELECT * FROM risk_rule WHERE rule_code=%s", (rule_code,))


def get_rule_for_update(conn, rule_id):
    return query_one(conn, "SELECT * FROM risk_rule WHERE id=%s FOR UPDATE", (rule_id,))


def insert_rule(conn, rule_code, rule_name, event_type, conditions_json, score, user_id):
    return execute_insert(conn, """INSERT INTO risk_rule
        (rule_code,rule_name,event_type,conditions_json,score,enabled,version,created_by,updated_by)
        VALUES (%s,%s,%s,%s,%s,1,1,%s,%s)""",
        (rule_code, rule_name, event_type, conditions_json, score, user_id, user_id))


def update_rule(conn, rule_id, expected_version, rule_name, event_type, conditions_json, score, updated_by):
    return execute(conn, """UPDATE risk_rule SET rule_name=%s,event_type=%s,conditions_json=%s,score=%s,
        version=version+1,updated_by=%s,updated_at=UTC_TIMESTAMP(3) WHERE id=%s AND version=%s""",
        (rule_name, event_type, conditions_json, score, updated_by, rule_id, expected_version))


def toggle_rule(conn, rule_id, enabled, updated_by):
    return execute(conn, """UPDATE risk_rule SET enabled=%s,version=version+1,updated_by=%s,
                   updated_at=UTC_TIMESTAMP(3) WHERE id=%s""", (enabled, updated_by, rule_id))


def insert_rule_version(conn, row, change_type, reason, method, user_id, username):
    return execute_insert(conn, """INSERT INTO rule_version
        (rule_id,rule_code,rule_name,event_type,version,change_type,conditions_json,score,enabled,
         change_reason,verify_method,user_id,username_snapshot)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (row["id"], row["rule_code"], row["rule_name"], row["event_type"], row["version"], change_type,
         row["conditions_json"], row["score"], row["enabled"], reason, method, user_id, username))


def list_rule_versions(conn, rule_id, page, page_size):
    total = query_one(conn, "SELECT COUNT(*) AS total FROM rule_version WHERE rule_id=%s", (rule_id,))["total"]
    rows = query_all(conn, "SELECT * FROM rule_version WHERE rule_id=%s ORDER BY version DESC LIMIT %s OFFSET %s",
                     (rule_id, page_size, (page - 1) * page_size))
    return rows, total


def get_rule_version(conn, version_id):
    return query_one(conn, "SELECT * FROM rule_version WHERE id=%s", (version_id,))


def get_thresholds(conn):
    return query_one(conn, _THRESHOLD)


def get_thresholds_for_update(conn):
    return query_one(conn, _THRESHOLD + " FOR UPDATE")


def count_pending_cases(conn):
    return query_one(conn, "SELECT COUNT(*) AS cnt FROM risk_case WHERE status IN ('pending_review','reviewing')")["cnt"]


def update_thresholds(conn, payload, baseline, user_id):
    return execute(conn, """UPDATE threshold_config SET review_threshold=%s,reject_threshold=%s,
        version=version+1,change_reason=%s,verify_method=%s,pending_case_baseline=%s,
        updated_by=%s,updated_at=UTC_TIMESTAMP(3) WHERE id=1 AND version=%s""",
        (payload["review_threshold"], payload["reject_threshold"], payload["change_reason"],
         payload["verify_method"], baseline, user_id, payload["version"]))


def list_version_snapshots(conn, ids):
    if not ids:
        return []
    return query_all(conn, """SELECT id AS rule_version_id,rule_id,rule_code,rule_name,version,score,enabled,
        conditions_json FROM rule_version WHERE id IN %s""", (tuple(ids),))
