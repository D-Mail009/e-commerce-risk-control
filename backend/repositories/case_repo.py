from core.database import execute, execute_insert, query_one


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
