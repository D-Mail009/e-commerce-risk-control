from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.deps import CurrentUser, get_request_id, require_roles
from core.response import ok
from services import rule_service

router = APIRouter()
strategist = Depends(require_roles("strategist"))
rid = Depends(get_request_id)


class ChangeRequest(BaseModel):
    change_reason: str = Field(min_length=5, max_length=200)
    verify_method: str


class RuleFields(ChangeRequest):
    rule_name: str = Field(min_length=2, max_length=40)
    event_type: str
    conditions: dict[str, Any]
    score: int = Field(strict=True, ge=1, le=100)


class RuleCreateRequest(RuleFields):
    rule_code: str = Field(min_length=2, max_length=32)


class RuleUpdateRequest(RuleFields):
    version: int = Field(strict=True, ge=1)


class RuleToggleRequest(ChangeRequest):
    enabled: Any


class ThresholdUpdateRequest(ChangeRequest):
    version: int = Field(strict=True, ge=1)
    review_threshold: int = Field(strict=True, ge=1, le=98)
    reject_threshold: int = Field(strict=True, ge=2, le=99)


@router.get("/rules")
def list_rules(keyword: str | None = Query(None, max_length=64), event_type: str | None = None,
               enabled: int | None = Query(None, ge=0, le=1), page: int = Query(1, ge=1),
               page_size: int = Query(20, ge=1, le=100),
               current_user: CurrentUser = strategist, request_id: str = rid):
    filters = dict(keyword=keyword, event_type=event_type, enabled=None if enabled is None else bool(enabled))
    return ok(rule_service.list_rules(filters, page, page_size), request_id)


@router.get("/rules/{rule_id}")
def get_rule(rule_id: int, current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(rule_service.get_rule(rule_id), request_id)


@router.post("/rules")
def create_rule(body: RuleCreateRequest, current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(rule_service.create_rule(body.model_dump(), current_user, request_id), request_id)


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, body: RuleUpdateRequest, current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(rule_service.update_rule(rule_id, body.model_dump(), current_user, request_id), request_id)


@router.post("/rules/{rule_id}/toggle")
def toggle_rule(rule_id: int, body: RuleToggleRequest, current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(rule_service.toggle_rule(rule_id, body.model_dump(), current_user, request_id), request_id)


@router.get("/rules/{rule_id}/versions")
def list_rule_versions(rule_id: int, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                       current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(rule_service.list_rule_versions(rule_id, page, page_size), request_id)


@router.get("/thresholds")
def get_thresholds(current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(rule_service.get_thresholds(), request_id)


@router.put("/thresholds")
def update_thresholds(body: ThresholdUpdateRequest, current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(rule_service.update_thresholds(body.model_dump(), current_user, request_id), request_id)
