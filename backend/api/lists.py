from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from pydantic import BaseModel, Field

from api.deps import CurrentUser, get_request_id, require_roles
from core.response import ok
from services import list_service

router = APIRouter()
strategist = Depends(require_roles("strategist"))
rid = Depends(get_request_id)


class ListUpdateRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=200)
    expire_at: str | None = None


class ListCreateRequest(ListUpdateRequest):
    list_type: str
    dimension: str
    value: str = Field(min_length=1, max_length=255)


class ListRemoveRequest(BaseModel):
    remove_reason: str = Field(min_length=2, max_length=200)


@router.get("/lists")
def list_entries(list_type: str | None = None, dimension: str | None = None,
                 effective_status: str | None = None, keyword: str | None = Query(None, max_length=255),
                 page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                 current_user: CurrentUser = strategist, request_id: str = rid):
    filters = dict(list_type=list_type, dimension=dimension, effective_status=effective_status, keyword=keyword)
    return ok(list_service.list_entries(filters, page, page_size), request_id)


@router.post("/lists")
def create_entry(body: ListCreateRequest, current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(list_service.create_entry(body.model_dump(), current_user, request_id), request_id)


@router.post("/lists/import")
def import_entries(file: UploadFile = File(...), current_user: CurrentUser = strategist, request_id: str = rid):
    data = file.file.read(list_service.MAX_BYTES + 1)
    return ok(list_service.import_entries(data, file.filename or "", current_user, request_id), request_id)


@router.get("/lists/import-template")
def download_template(current_user: CurrentUser = strategist):
    return Response(list_service.download_template(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="list-import-template.csv"'})


@router.put("/lists/{entry_id}")
def update_entry(entry_id: int, body: ListUpdateRequest, current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(list_service.update_entry(entry_id, body.model_dump(), current_user, request_id), request_id)


@router.post("/lists/{entry_id}/remove")
def remove_entry(entry_id: int, body: ListRemoveRequest, current_user: CurrentUser = strategist, request_id: str = rid):
    return ok(list_service.remove_entry(entry_id, body.model_dump(), current_user, request_id), request_id)
