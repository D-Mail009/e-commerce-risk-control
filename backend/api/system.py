from fastapi import APIRouter, Depends, Query

from api.deps import CurrentUser, get_request_id, require_roles
from core.response import ok
from services import system_service

router = APIRouter()
admin = Depends(require_roles("admin"))


@router.get("/system/accounts")
def list_accounts(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                  current_user: CurrentUser = admin, request_id: str = Depends(get_request_id)):
    return ok(system_service.list_accounts(page, page_size), request_id)


@router.get("/system/params")
def get_system_params(current_user: CurrentUser = admin, request_id: str = Depends(get_request_id)):
    return ok(system_service.get_system_params(), request_id)
