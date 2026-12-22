from core import config
from core.database import read_connection
from core.response import page_result, to_bj_str
from domain.enums import FAIL_CLOSED_EVENTS, FAIL_OPEN_EVENTS
from repositories import user_repo


def list_accounts(page, page_size):
    with read_connection() as conn:
        rows, total = user_repo.list_users(conn, page, page_size)
    return page_result([dict(user_id=r["id"], username=r["username"], display_name=r["display_name"],
                             role=r["role"], status=r["status"], created_at=to_bj_str(r["created_at"]))
                        for r in rows], total, page, page_size)


def get_system_params():
    return dict(response_time_budget_ms=config.DECISION_BUDGET_MS, feature_windows=config.FEATURE_WINDOWS,
                merge_window_minutes=config.MERGE_WINDOW_MINUTES, grey_default_days=config.GREY_DEFAULT_DAYS,
                graph_node_limit=config.GRAPH_MAX_NODES, audit_retention_days=config.AUDIT_RETENTION_DAYS,
                fallback_policy=dict(fail_open_events=FAIL_OPEN_EVENTS, fail_closed_events=FAIL_CLOSED_EVENTS))
