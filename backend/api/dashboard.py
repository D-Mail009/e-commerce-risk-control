from fastapi import APIRouter, Depends, Query

from api.deps import CurrentUser, get_current_user, get_request_id
from core.response import ok
from services import dashboard_service

router = APIRouter()


@router.get("/dashboard/overview")
def get_overview(time_range: str = "today", current_user: CurrentUser = Depends(get_current_user),
                 request_id: str = Depends(get_request_id)):
    return ok(dashboard_service.get_overview(time_range, current_user), request_id)


@router.get("/dashboard/degrade")
def get_degrade(time_range: str = "today", event_no: str | None = Query(None, max_length=32),
                fault_type: str | None = None, fallback_action: str | None = None,
                page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                event_type: str | None = None, sort_order: str = "desc",
                current_user: CurrentUser = Depends(get_current_user), request_id: str = Depends(get_request_id)):
    return ok(dashboard_service.get_degrade(time_range, event_no, fault_type, fallback_action, page,
                                            page_size, event_type, sort_order), request_id)
