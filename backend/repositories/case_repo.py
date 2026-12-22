from core.database import execute, execute_insert, query_all, query_one


def find_merge_candidate_for_update(conn, buyer_id, event_type, event_time):
    return query_one(conn, """
        SELECT id, case_no, risk_level, risk_score, event_count, first_event_time, last_event_time,
        claimed_by FROM risk_case WHERE buyer_id = %s AND event_type = %s AND source = 'system_review' AND
        status IN ('pending_review', 'reviewing') AND first_event_time <= %s AND %s <
        DATE_ADD(first_event_time, INTERVAL 1 HOUR) ORDER BY first_event_time DESC, id ASC LIMIT 1 FOR UPDATE""",
        (buyer_id, event_type, event_time, event_time))


def append_event_to_case(conn, case_id, new_risk_level, new_risk_score, event_time):
    return execute(conn, """
        UPDATE risk_case SET event_count = event_count + 1, risk_level = %s, risk_score = %s, last_event_time
        = GREATEST(last_event_time, %s), updated_at = UTC_TIMESTAMP(3) WHERE id = %s""",
        (new_risk_level, new_risk_score, event_time, case_id))


def insert_case(conn, case_no, buyer_id, event_type, source, status, risk_level, risk_score,
        event_count, first_event_time, last_event_time, original_conclusion, final_conclusion,
        closed_at):
    return execute_insert(conn, """
        INSERT INTO risk_case (case_no, buyer_id, event_type, source, status, current_round, risk_level,
        risk_score, event_count, first_event_time, last_event_time, original_conclusion, final_conclusion,
        closed_at) VALUES (%s, %s, %s, %s, %s, 1, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (case_no, buyer_id, event_type, source, status, risk_level, risk_score, event_count,
         first_event_time, last_event_time, original_conclusion, final_conclusion, closed_at))


_CARD = """c.id AS case_id,c.case_no,c.buyer_id,b.buyer_no,c.event_type,c.source,c.status,
    c.current_round,c.risk_level,c.risk_score,c.event_count,c.first_event_time,c.last_event_time,
    c.claimed_by,u.display_name AS claimed_by_name,c.original_conclusion,c.final_conclusion"""
_BASE = " FROM risk_case c JOIN buyers b ON b.id=c.buyer_id LEFT JOIN users u ON u.id=c.claimed_by "


def _filters(filters):
    clauses, args = ["1=1"], []
    for key, op in (("source", "="), ("risk_level", "="), ("event_type", "="),
                    ("trigger_time_start", ">="), ("trigger_time_end", "<=")):
        if filters.get(key):
            column = "last_event_time" if key.startswith("trigger_time") else key
            clauses.append("c." + column + op + "%s")
            args.append(filters[key])
    if filters.get("keyword"):
        clauses.append("(c.case_no LIKE %s OR b.buyer_no LIKE %s)")
        args.extend(["%" + filters["keyword"] + "%"] * 2)
    return " WHERE " + " AND ".join(clauses), args


def list_cases(conn, filters, page, page_size, user_id):
    where, args = _filters(filters)
    quick = filters.get("quick_view")
    if quick == "pending":
        where += " AND c.status='pending_review'"
    elif quick == "my_reviewing":
        where += " AND c.status='reviewing' AND c.claimed_by=%s"
        args.append(user_id)
    elif quick == "resolved_auto_reject":
        where += " AND c.status='resolved' AND c.source='system_auto_reject'"
    elif quick != "all":
        where += " AND c.status IN %s"
        args.append(filters["status"])
    total = query_one(conn, "SELECT COUNT(*) AS total" + _BASE + where, args)["total"]
    rows = query_all(conn, "SELECT " + _CARD + _BASE + where + " ORDER BY c.created_at DESC,c.id DESC LIMIT %s OFFSET %s",
                     [*args, page_size, (page - 1) * page_size])
    return rows, total


def count_cases_by_status(conn, filters):
    where, args = _filters(filters)
    return query_all(conn, "SELECT c.status,COUNT(*) AS n" + _BASE + where + " GROUP BY c.status", args)


def find_case(conn, case_no):
    return query_one(conn, "SELECT " + _CARD + """,c.claimed_at,c.closed_at,c.last_reopen_by,
        r.display_name AS last_reopen_by_name,c.last_reopen_reason,c.last_reopened_at,c.archived_at,
        a.display_name AS archived_by_name""" + _BASE + """
        LEFT JOIN users r ON r.id=c.last_reopen_by LEFT JOIN users a ON a.id=c.archived_by
        WHERE c.case_no=%s""", (case_no,))


def find_case_for_update(conn, case_no):
    return query_one(conn, "SELECT * FROM risk_case WHERE case_no=%s FOR UPDATE", (case_no,))


def claim_case(conn, case_no, round_no, user_id):
    return execute(conn, """UPDATE risk_case SET status='reviewing',claimed_by=%s,claimed_at=UTC_TIMESTAMP(3)
        WHERE case_no=%s AND status='pending_review' AND current_round=%s""", (user_id, case_no, round_no))


def release_case(conn, case_no, round_no, user_id):
    return execute(conn, """UPDATE risk_case SET status='pending_review',claimed_by=NULL,claimed_at=NULL
        WHERE case_no=%s AND status='reviewing' AND current_round=%s AND claimed_by=%s""", (case_no, round_no, user_id))


def list_case_actions(conn, case_id):
    return query_all(conn, """SELECT id,round_no,action_type,conclusion,reason,user_id,username_snapshot AS username,
        blacklist_confirm_status,blacklist_confirmed_at,created_at FROM case_actions
        WHERE case_id=%s ORDER BY created_at,id""", (case_id,))


def find_confirmation(conn, case_id, pending_only=False):
    sql = """SELECT a.id AS confirm_batch_id,a.blacklist_confirm_status,a.blacklist_confirmed_at,
        a.blacklist_confirm_by AS blacklist_confirmed_by,u.display_name AS blacklist_confirmed_by_name,
        a.blacklist_confirm_result AS items FROM case_actions a LEFT JOIN users u ON u.id=a.blacklist_confirm_by
        WHERE a.case_id=%s AND a.action_type='reverse' AND a.conclusion='manual_pass'"""
    if pending_only:
        sql += " AND a.blacklist_confirm_status='pending'"
    return query_one(conn, sql + " ORDER BY a.id DESC LIMIT 1", (case_id,))


def latest_recovery(conn, case_id):
    batch = query_one(conn, """SELECT b.id AS batch_id,b.batch_no,b.case_action_id,b.overall_result,b.finished_at,
        b.total_count,b.recovered_count,b.not_required_count,b.failed_count,b.initiated_by,
        u.display_name AS initiated_by_name,b.created_at FROM recovery_batches b
        JOIN users u ON u.id=b.initiated_by WHERE b.case_id=%s ORDER BY b.id DESC LIMIT 1""", (case_id,))
    if batch:
        batch["items"] = query_all(conn, """SELECT i.id AS item_id,i.object_type,i.object_no,i.event_id,
            e.event_no,i.result,i.reason,i.processed_at FROM recovery_items i LEFT JOIN risk_event e ON e.id=i.event_id
            WHERE i.batch_id=%s ORDER BY i.id""", (batch["batch_id"],))
    return batch


def resolve(conn, case_id, conclusion):
    execute(conn, """UPDATE risk_case SET status='resolved',original_conclusion=COALESCE(original_conclusion,%s),
        final_conclusion=%s,closed_at=UTC_TIMESTAMP(3),claimed_by=NULL,claimed_at=NULL WHERE id=%s""",
        (conclusion, conclusion, case_id))


def reopen(conn, case_id, user_id, reason):
    execute(conn, """UPDATE risk_case SET current_round=current_round+1,status='pending_review',last_reopen_by=%s,
        last_reopen_reason=%s,last_reopened_at=UTC_TIMESTAMP(3),claimed_by=NULL,claimed_at=NULL WHERE id=%s""",
        (user_id, reason, case_id))


def archive(conn, case_id, user_id):
    execute(conn, """UPDATE risk_case SET status='archived',archived_at=UTC_TIMESTAMP(3),archived_by=%s
        WHERE id=%s""", (user_id, case_id))


def find_case_action(conn, case_id, round_no, action):
    return query_one(conn, """SELECT id,conclusion,blacklist_targets,user_id,after_state FROM case_actions
        WHERE case_id=%s AND round_no=%s AND action_type=%s""", (case_id, round_no, action))


def insert_case_action(conn, data):
    return execute_insert(conn, """INSERT INTO case_actions(case_id,round_no,action_type,conclusion,
        blacklist_targets,user_id,username_snapshot,reason,before_state,after_state,blacklist_confirm_status,
        blacklist_confirm_result) VALUES (%(case_id)s,%(round_no)s,%(action)s,%(conclusion)s,%(targets)s,
        %(user_id)s,%(username)s,%(reason)s,%(before)s,%(after)s,%(confirm_status)s,%(candidates)s)""", data)


def find_action_by_id_for_update(conn, action_id):
    return query_one(conn, "SELECT * FROM case_actions WHERE id=%s FOR UPDATE", (action_id,))


def update_blacklist_confirm(conn, action_id, decisions, user_id):
    execute(conn, """UPDATE case_actions SET blacklist_confirm_status='confirmed',blacklist_confirm_result=%s,
        blacklist_confirm_by=%s,blacklist_confirmed_at=UTC_TIMESTAMP(3) WHERE id=%s""", (decisions, user_id, action_id))


def has_unfinished_recovery_batch(conn, case_id):
    return query_one(conn, "SELECT id FROM recovery_batches WHERE case_id=%s AND finished_at IS NULL LIMIT 1",
                     (case_id,))


def create_recovery_batch(conn, number, case_id, action_id, user_id, objects):
    batch_id = execute_insert(conn, """INSERT INTO recovery_batches(batch_no,case_id,case_action_id,
        total_count,initiated_by) VALUES (%s,%s,%s,%s,%s)""", (number, case_id, action_id, len(objects), user_id))
    for (kind, number), event in objects.items():
        execute(conn, """INSERT INTO recovery_items(batch_id,event_id,object_type,object_no)
            VALUES (%s,%s,%s,%s)""", (batch_id, event["id"], kind, number))


def find_recovery_batch_for_update(conn, action_id):
    return query_one(conn, "SELECT * FROM recovery_batches WHERE case_action_id=%s FOR UPDATE", (action_id,))


def next_recovery_item(conn, batch_id):
    return query_one(conn, """SELECT * FROM recovery_items WHERE batch_id=%s AND result IS NULL
        ORDER BY id LIMIT 1 FOR UPDATE""", (batch_id,))


def update_recovery_item(conn, item_id, result, reason):
    execute(conn, """UPDATE recovery_items SET result=%s,reason=%s,processed_at=UTC_TIMESTAMP(3)
        WHERE id=%s AND result IS NULL""", (result, reason, item_id))


def finish_recovery(conn, batch_id, counts):
    return execute(conn, """UPDATE recovery_batches SET overall_result=%s,recovered_count=%s,
        not_required_count=%s,failed_count=%s,finished_at=UTC_TIMESTAMP(3)
        WHERE id=%s AND finished_at IS NULL""",
        ("failed" if counts["failed"] else "success", counts["recovered"], counts["not_required"],
         counts["failed"], batch_id))


def count_pending_review_cases(conn):
    return query_one(conn, "SELECT COUNT(*) AS n FROM risk_case WHERE status='pending_review'")["n"]


def count_auto_reject_cases(conn, start, end):
    return query_one(conn, """SELECT COUNT(*) AS n FROM risk_case WHERE source='system_auto_reject'
        AND created_at BETWEEN %s AND %s""", (start, end))["n"]
