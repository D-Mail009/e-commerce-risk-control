from fastapi import APIRouter, Depends, Query

from api.deps import CurrentUser, get_request_id, require_roles
from core.response import ok
from services import audit_service

router = APIRouter()
admin = Depends(require_roles("admin"))


@router.get("/audit-logs")
def list_audit_logs(action_type: str | None = None, operator: str | None = None,
                    object_id: str | None = None, start_time: str | None = None, end_time: str | None = None,
                    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                    current_user: CurrentUser = admin, request_id: str = Depends(get_request_id)):
    filters = dict(action_type=action_type, operator=operator, object_id=object_id,
                   start_time=start_time, end_time=end_time)
    return ok(audit_service.list_audit_logs(filters, page, page_size), request_id)


@router.get("/audit-logs/verify")
def verify_chain(current_user: CurrentUser = admin, request_id: str = Depends(get_request_id)):
    return ok(audit_service.verify_chain(), request_id)


@router.get("/audit-logs/{audit_id}")
def get_audit_log(audit_id: int, current_user: CurrentUser = admin, request_id: str = Depends(get_request_id)):
    return ok(audit_service.get_audit_log(audit_id), request_id)
