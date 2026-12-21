from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.deps import CurrentUser, get_current_user, get_request_id
from core.response import SuccessResponse, ok
from services import auth_service

router = APIRouter()


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class LoginUser(BaseModel):
    user_id: int
    username: str
    display_name: str
    role: str


class LoginData(BaseModel):
    token: str
    token_type: str
    expires_in: int
    user: LoginUser


class MeData(LoginUser):
    status: str


@router.post("/auth/login", response_model=SuccessResponse[LoginData])
def login(body: LoginRequest, request_id: str = Depends(get_request_id)) -> dict:
    return ok(auth_service.login(body.username, body.password), request_id)


@router.post("/auth/logout", response_model=SuccessResponse[None])
def logout(current_user: CurrentUser = Depends(get_current_user),
           request_id: str = Depends(get_request_id)) -> dict:
    return ok(auth_service.logout(current_user), request_id)


@router.get("/auth/me", response_model=SuccessResponse[MeData])
def me(current_user: CurrentUser = Depends(get_current_user),
       request_id: str = Depends(get_request_id)) -> dict:
    return ok(auth_service.me(current_user), request_id)
