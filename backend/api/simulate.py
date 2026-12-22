from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.deps import CurrentUser, get_request_id, require_roles
from core.response import ok
from services import simulate_service

router = APIRouter()
allowed = Depends(require_roles("reviewer", "strategist"))


class SimulateRunRequest(BaseModel):
    event_type: str
    event_basic: dict[str, Any] = Field(default_factory=dict)
    features: dict[str, Any]
    sample_event_no: str | None = Field(None, max_length=32)
    simulate_fault: str | None = None


@router.post("/simulate")
def run_simulation(body: SimulateRunRequest, current_user: CurrentUser = allowed,
                   request_id: str = Depends(get_request_id)):
    return ok(simulate_service.run_simulation(body.model_dump(), current_user), request_id)


@router.get("/simulate/samples")
def list_samples(event_type: str | None = None, keyword: str | None = Query(None, max_length=64),
                 page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                 current_user: CurrentUser = allowed, request_id: str = Depends(get_request_id)):
    return ok(simulate_service.list_samples(event_type, keyword, page, page_size), request_id)
