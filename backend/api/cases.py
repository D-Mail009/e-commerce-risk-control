from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.deps import CurrentUser, get_request_id, require_roles
from core.response import ok
from services import case_service

router = APIRouter()
reviewer = Depends(require_roles("reviewer"))
rid = Depends(get_request_id)


class ClaimRequest(BaseModel):
    round_no: int = Field(strict=True, ge=1)


class ReleaseRequest(ClaimRequest):
    release_reason: str | None = Field(None, max_length=200)


@router.get("/cases")
def list_cases(quick_view: str | None = None, status: str | None = None, source: str | None = None,
               risk_level: str | None = None, event_type: str | None = None,
               keyword: str | None = Query(None, max_length=32), trigger_time_start: str | None = None,
               trigger_time_end: str | None = None, page: int = Query(1, ge=1),
               page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = reviewer, request_id: str = rid):
    filters = dict(quick_view=quick_view, status=status, source=source, risk_level=risk_level, event_type=event_type,
                   keyword=keyword, trigger_time_start=trigger_time_start, trigger_time_end=trigger_time_end)
    return ok(case_service.list_cases(filters, page, page_size, current_user), request_id)


@router.get("/cases/{case_no}")
def get_case_detail(case_no: str, current_user: CurrentUser = reviewer, request_id: str = rid):
    return ok(case_service.get_case_detail(case_no, current_user), request_id)


@router.get("/cases/{case_no}/audit-trail")
def list_case_audit_trail(case_no: str, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                          current_user: CurrentUser = reviewer, request_id: str = rid):
    return ok(case_service.list_case_audit_trail(case_no, page, page_size), request_id)


@router.post("/cases/{case_no}/claim")
def claim_case(case_no: str, body: ClaimRequest, current_user: CurrentUser = reviewer, request_id: str = rid):
    return ok(case_service.claim_case(case_no, body.round_no, current_user), request_id)


@router.post("/cases/{case_no}/release")
def release_case(case_no: str, body: ReleaseRequest, current_user: CurrentUser = reviewer, request_id: str = rid):
    return ok(case_service.release_case(case_no, body.round_no, body.release_reason, current_user), request_id)


class BlacklistTarget(BaseModel):
    dimension: str
    value: str = Field(min_length=1, max_length=255)


class ReverseRequest(ClaimRequest):
    conclusion: str
    reason: str = Field(min_length=2, max_length=200)


class DisposeRequest(ReverseRequest):
    blacklist_targets: list[BlacklistTarget] = Field(default_factory=list, max_length=20)


class ReopenRequest(ClaimRequest):
    reason: str = Field(min_length=2, max_length=255)


class BlacklistConfirmItem(BaseModel):
    list_entry_id: int = Field(strict=True, ge=1)
    decision: str


class BlacklistConfirmRequest(BaseModel):
    confirm_batch_id: int = Field(strict=True, ge=1)
    items: list[BlacklistConfirmItem] = Field(min_length=1)


class ArchiveRequest(ClaimRequest):
    reason: str | None = Field(None, max_length=255)


@router.post("/cases/{case_no}/dispose")
def dispose_case(case_no: str, body: DisposeRequest,
                  current_user: CurrentUser = reviewer, request_id: str = rid):
    return ok(case_service.dispose_case(case_no, body.model_dump(), current_user, request_id), request_id)


@router.post("/cases/{case_no}/reopen")
def reopen_case(case_no: str, body: ReopenRequest,
                  current_user: CurrentUser = reviewer, request_id: str = rid):
    return ok(case_service.reopen_case(case_no, body.model_dump(), current_user, request_id), request_id)


@router.post("/cases/{case_no}/reverse")
def reverse_case(case_no: str, body: ReverseRequest,
                  current_user: CurrentUser = reviewer, request_id: str = rid):
    return ok(case_service.reverse_case(case_no, body.model_dump(), current_user, request_id), request_id)


@router.post("/cases/{case_no}/blacklist-confirm")
def confirm_blacklist(case_no: str, body: BlacklistConfirmRequest,
                  current_user: CurrentUser = reviewer, request_id: str = rid):
    return ok(case_service.confirm_blacklist(case_no, body.model_dump(), current_user, request_id), request_id)


@router.post("/cases/{case_no}/archive")
def archive_case(case_no: str, body: ArchiveRequest,
                  current_user: CurrentUser = reviewer, request_id: str = rid):
    return ok(case_service.archive_case(case_no, body.model_dump(), current_user, request_id), request_id)
