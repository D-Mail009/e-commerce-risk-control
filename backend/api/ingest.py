from typing import Any

from fastapi import APIRouter, Body, Depends

from api.deps import CurrentUser, get_current_user, get_request_id
from core.response import ok
from services import ingest_service

router = APIRouter()


@router.post("/events/ingest")
def ingest_event(payload: dict[str, Any] = Body(...), current_user: CurrentUser = Depends(get_current_user),
                 request_id: str = Depends(get_request_id)) -> dict:
    return ok(ingest_service.ingest_event(payload, current_user, request_id), request_id)
