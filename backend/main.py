import logging
import re
from contextlib import asynccontextmanager
from importlib import import_module
from time import perf_counter
from typing import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from core.config import validate_startup_config
from core.database import close_pool, init_pool
from core.exceptions import register_exception_handlers, unexpected_error
from core.response import generate_request_id, mask_phone

APP_TITLE = "电商风险控制系统"
ROUTER_SPECS = (("auth", "认证与会话"),)
logger = logging.getLogger("risk")


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_startup_config()
    # 原生访问日志含完整 URL 及查询参数，改用下方只记录路由模板的日志。
    access = logging.getLogger("uvicorn.access")
    previous = access.disabled
    access.disabled = True
    try:
        init_pool()
        yield
    finally:
        access.disabled = previous
        close_pool()


async def request_id_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    started = perf_counter()
    rid = request.headers.get("X-Request-Id", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", rid):
        rid = generate_request_id()
    request.state.request_id = rid
    request.state.log_id = re.sub(r"1[0-9]{10}", lambda m: mask_phone(m[0]), rid)
    try:
        response = await call_next(request)
    except Exception as exc:
        # 在 ASGI ServerErrorMiddleware 重新抛出原异常给 Uvicorn 之前截获。
        response = await unexpected_error(request, exc)
    response.headers["X-Request-Id"] = rid
    logger.info(
        "request_id=%s user_id=%s stage=%s elapsed_ms=%.2f status=%d code=%d",
        request.state.log_id, getattr(request.state, "user_id", None),
        getattr(request.scope.get("route"), "path", "unmatched"),
        (perf_counter() - started) * 1000, response.status_code, getattr(request.state, "code", 0),
    )
    return response


def create_app() -> FastAPI:
    app = FastAPI(title=APP_TITLE, lifespan=lifespan, redirect_slashes=False)
    app.middleware("http")(request_id_middleware)
    register_exception_handlers(app)
    for module, tag in ROUTER_SPECS:
        app.include_router(import_module(f"api.{module}").router, prefix="/api", tags=[tag])
    return app


app = create_app()
