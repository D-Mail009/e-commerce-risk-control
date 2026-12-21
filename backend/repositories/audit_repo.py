from core.database import execute, execute_insert, query_all, query_one

_SELECT = """SELECT id, chain_seq, prev_hash, record_hash, action_type, user_id, username_snapshot,
             object_type, object_id, before_json, after_json, reason, request_id, created_at FROM audit_log """
_HEAD = "SELECT id, last_seq, last_hash, updated_at FROM audit_head WHERE id = 1"


def get_audit_head(conn):
    return query_one(conn, _HEAD)


def lock_audit_head(conn):
    return query_one(conn, _HEAD + " FOR UPDATE")


def update_audit_head(conn, last_seq, last_hash):
    return execute(conn, """UPDATE audit_head SET last_seq=%s, last_hash=%s,
                   updated_at=UTC_TIMESTAMP(3) WHERE id=1""", (last_seq, last_hash))


def insert_audit_log(conn, row):
    return execute_insert(conn, """
        INSERT INTO audit_log (chain_seq,prev_hash,record_hash,action_type,user_id,username_snapshot,
            object_type,object_id,before_json,after_json,reason,request_id,created_at)
        VALUES (%(chain_seq)s,%(prev_hash)s,%(record_hash)s,%(action_type)s,%(user_id)s,
            %(username_snapshot)s,%(object_type)s,%(object_id)s,%(before_json)s,%(after_json)s,
            %(reason)s,%(request_id)s,%(created_at)s)""", row)


def get_audit_log(conn, audit_id):
    return query_one(conn, _SELECT + "WHERE id=%s", (audit_id,))


def iter_audit_chain(conn, after_seq, batch_size=500):
    return query_all(conn, _SELECT + "WHERE chain_seq>%s ORDER BY chain_seq LIMIT %s", (after_seq, batch_size))


def _page(conn, where, args, order, page, page_size):
    total = query_one(conn, "SELECT COUNT(*) AS total FROM audit_log " + where, args)["total"]
    rows = query_all(conn, _SELECT + where + order + " LIMIT %s OFFSET %s",
                     [*args, page_size, (page - 1) * page_size])
    return rows, total


def list_audit_by_object(conn, object_type, object_id, page, page_size):
    return _page(conn, "WHERE object_type=%s AND object_id=%s", [object_type, object_id],
                 " ORDER BY created_at, id", page, page_size)


def list_audit_logs(conn, filters, page, page_size):
    clauses, args = [], []
    for field, sql in (("action_type", "action_type=%s"), ("operator", "username_snapshot LIKE %s"),
                       ("object_id", "object_id LIKE %s"), ("start_time", "created_at>=%s"),
                       ("end_time", "created_at<=%s")):
        value = filters.get(field)
        if value:
            clauses.append(sql)
            args.append("%" + value + "%" if "LIKE" in sql else value)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    return _page(conn, where, args, " ORDER BY created_at DESC, id DESC", page, page_size)
