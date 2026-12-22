from datetime import datetime, timedelta

from core.database import read_connection
from core.exceptions import BizError
from core.response import BJ_TZ, UTC_TZ, fmt_money, page_result, to_bj_str
from domain.enums import EVENT_TYPES, FAULT_TYPES
from repositories import case_repo, event_repo


def _window(time_range, now):
    days = {"today": 1, "7d": 7, "30d": 30}.get(time_range)
    if not days:
        raise BizError(10002)
    tomorrow = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    end = tomorrow.astimezone(UTC_TZ).replace(tzinfo=None)
    return end - timedelta(days=days), end - timedelta(milliseconds=1)


def _rate(part, total):
    return round(part * 100 / total, 2) if total else 0


def _trend(conn, start, end, hourly):
    unit = "hour" if hourly else "day"
    existing = {row["label"]: row for row in event_repo.get_dashboard_trend(conn, start, end, unit)}
    buckets = []
    t = start
    while t <= end:
        label = t.replace(tzinfo=UTC_TZ).astimezone(BJ_TZ).strftime("%H:00" if hourly else "%Y-%m-%d")
        row = existing.get(label, dict(label=label, event_count=0, reject_count=0))
        buckets.append(dict(row, intercept_rate=_rate(row["reject_count"], row["event_count"])))
        t += timedelta(hours=1 if hourly else 24)
    return dict(granularity=unit, buckets=buckets)


def _view(rows):
    return [dict(row, event_time=to_bj_str(row["event_time"]), degraded=bool(row["degraded"])) for row in rows]


def get_overview(time_range, current_user):
    now = datetime.now(BJ_TZ)
    start, end = _window(time_range, now)
    with read_connection() as conn:
        conn.begin()
        metrics = event_repo.get_dashboard_event_metrics(conn, start, end)
        distribution = {k: metrics.pop(k) for k in ("low", "medium", "high")}
        rejects = metrics.pop("reject_count")
        metrics.update(intercept_rate=_rate(rejects, metrics["event_count"]),
                       pending_case_count=case_repo.count_pending_review_cases(conn),
                       auto_reject_count=case_repo.count_auto_reject_cases(conn, start, end),
                       estimated_recovered_amount=fmt_money(event_repo.get_dashboard_recovered_amount(conn, start, end)))
        top = event_repo.get_dashboard_rule_top10(conn, start, end)
        for row in top:
            row["reject_share"] = _rate(row.pop("rejected_hits"), rejects)
        return dict(range=time_range, generated_at=to_bj_str(now), metrics=metrics,
                    trend=_trend(conn, start, end, time_range == "today"), risk_level_distribution=distribution,
                    rule_top10=top, recent_events=_view(event_repo.list_recent_judged_events(conn)),
                    simulation_disclaimer="效果类指标基于模拟数据环境统计，结论不代表真实电商业务的风控能力")


def get_degrade(time_range, event_no, fault_type, fallback_action, page, page_size, event_type=None, sort_order="desc"):
    if (fault_type not in (None, *FAULT_TYPES) or fallback_action not in (None, "fail_open", "fail_closed")
            or event_type not in (None, *EVENT_TYPES) or sort_order not in ("asc", "desc")):
        raise BizError(10002)
    start, end = _window(time_range, datetime.now(BJ_TZ))
    with read_connection() as conn:
        conn.begin()
        count = event_repo.count_degrade_pass(conn, start, end)
        rows, total = event_repo.list_degrade_events(conn, start, end, event_no, fault_type, fallback_action,
                                                     page, page_size, event_type, sort_order)
        return dict(page_result(_view(rows), total, page, page_size), range=time_range, degrade_pass_count=count)
