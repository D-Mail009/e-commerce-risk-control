from core.database import execute, execute_insert, query_one, query_all

_KEY = "SELECT * FROM list_entry WHERE dimension=%s AND value=%s AND list_type=%s"
_VIEW = """SELECT l.*, c.display_name AS created_by_name, r.display_name AS removed_by_name,
           CASE WHEN l.status='removed' THEN 'removed' WHEN l.expire_at<=%s THEN 'expired'
           ELSE 'active' END AS effective_status
           FROM list_entry l LEFT JOIN users c ON c.id=l.created_by LEFT JOIN users r ON r.id=l.removed_by """


def find_list_entry(conn, dimension, value, list_type):
    return query_one(conn, _KEY, (dimension, value, list_type))


def find_list_entry_for_update(conn, dimension, value, list_type):
    return query_one(conn, _KEY + " FOR UPDATE", (dimension, value, list_type))


def get_list_entry_by_id_for_update(conn, entry_id):
    return query_one(conn, "SELECT * FROM list_entry WHERE id=%s FOR UPDATE", (entry_id,))


def get_entry_view(conn, entry_id, now):
    return query_one(conn, _VIEW + "WHERE l.id=%s", (now, entry_id))


def list_entries(conn, filters, page, page_size, now):
    sql = " FROM (" + _VIEW + ") entries WHERE 1=1"
    args = [now]
    for key in ("list_type", "dimension", "effective_status"):
        if filters.get(key):
            sql += " AND " + key + "=%s"
            args.append(filters[key])
    if filters.get("keyword"):
        sql += " AND value LIKE %s"
        args.append("%" + filters["keyword"] + "%")
    count = query_one(conn, "SELECT COUNT(*) AS total" + sql, args)
    rows = query_all(conn, "SELECT *" + sql + " ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s",
                     [*args, page_size, (page - 1) * page_size])
    return rows, count["total"]


def insert_list_entry(conn, list_type, dimension, value, reason, expire_at, created_by):
    return execute_insert(conn, """INSERT INTO list_entry(list_type,dimension,value,reason,expire_at,status,created_by)
        VALUES (%s,%s,%s,%s,%s,'active',%s)""", (list_type, dimension, value, reason, expire_at, created_by))


def reactivate_list_entry(conn, entry_id, reason, expire_at, created_by):
    return execute(conn, """UPDATE list_entry SET status='active',reason=%s,expire_at=%s,created_by=%s,
        created_at=UTC_TIMESTAMP(3),removed_by=NULL,removed_at=NULL,remove_reason=NULL,
        updated_at=UTC_TIMESTAMP(3) WHERE id=%s""", (reason, expire_at, created_by, entry_id))


def update_list_entry(conn, entry_id, reason, expire_at):
    return execute(conn, "UPDATE list_entry SET reason=%s,expire_at=%s,updated_at=UTC_TIMESTAMP(3) WHERE id=%s",
                   (reason, expire_at, entry_id))


def remove_list_entry(conn, entry_id, user_id, reason):
    return execute(conn, """UPDATE list_entry SET status='removed',removed_by=%s,removed_at=UTC_TIMESTAMP(3),
        remove_reason=%s,updated_at=UTC_TIMESTAMP(3) WHERE id=%s""", (user_id, reason, entry_id))


def find_active_entries_for_subjects(conn, subjects, now_utc):
    if not subjects:
        return []
    return query_all(conn, """SELECT id,list_type,dimension,value FROM list_entry
        WHERE status='active' AND (expire_at IS NULL OR expire_at>%s)
        AND (dimension,value) IN %s ORDER BY id""", (now_utc, tuple(subjects)))


def list_entries_for_import_check(conn, keys):
    return {key: find_list_entry_for_update(conn, *key) for key in sorted(set(keys))}


def lock_black_candidates(conn, subjects):
    return query_all(conn, """SELECT l.id AS list_entry_id,l.dimension,l.value,l.list_type,l.reason,l.expire_at,
        l.created_by,u.display_name AS created_by_name,l.created_at FROM list_entry l
        LEFT JOIN users u ON u.id=l.created_by WHERE (l.dimension,l.value) IN %s
        AND l.list_type='black' AND l.status='active' AND (l.expire_at IS NULL OR l.expire_at>UTC_TIMESTAMP(3))
        ORDER BY l.id FOR UPDATE OF l""", (tuple(sorted(subjects)),))
