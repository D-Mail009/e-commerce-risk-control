import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("risk")


class ErrorCode:
    INVALID_PARAM = 10001
    INVALID_ENUM = 10002
    INVALID_RULE_OR_THRESHOLD = 10003
    EVENT_HASH_MISMATCH = 20001
    BUYER_NOT_FOUND = 20002
    ORDER_NOT_FOUND = 20003
    LIST_ENTRY_EXISTS = 20004
    LIST_IMPORT_INVALID = 20005
    RULE_CODE_EXISTS = 20006
    CASE_NOT_FOUND = 30001
    CASE_STATUS_INVALID = 30002
    CASE_ACTION_MISMATCH = 30003
    BLACKLIST_BATCH_INVALID = 30004
    PENDING_BLACKLIST_CONFIRM = 30005
    UNFINISHED_RECOVERY = 30006
    CASE_ARCHIVED = 30007
    REOPEN_OPERATOR_CONFLICT = 30008
    LIST_ENTRY_IMMUTABLE = 30009
    UNAUTHORIZED = 30101
    TOKEN_INVALID = 30102
    ACCOUNT_DISABLED = 30103
    INVALID_CREDENTIALS = 30104
    FORBIDDEN = 30201
    NOT_FOUND = 30301
    ROUND_CONFLICT = 40001
    CASE_CLAIMED_BY_OTHER = 40002
    EVENT_IN_PROGRESS = 40003
    DUPLICATE_ACTION_DIFF_BODY = 40004
    BLACKLIST_ENTRY_CHANGED = 40005
    VERSION_CONFLICT = 40006
    INTERNAL_ERROR = 50001
    DB_UNAVAILABLE = 50002
    FALLBACK_WRITE_FAILED = 50003


ERROR_MESSAGES = {
    ErrorCode.INVALID_PARAM: "参数缺失或格式非法",
    ErrorCode.INVALID_ENUM: "枚举值非法",
    ErrorCode.INVALID_RULE_OR_THRESHOLD: "规则 AST 或阈值不合法",
    ErrorCode.EVENT_HASH_MISMATCH: "同事件号请求内容不一致",
    ErrorCode.BUYER_NOT_FOUND: "涉事买家未注册",
    ErrorCode.ORDER_NOT_FOUND: "关联订单不存在",
    ErrorCode.LIST_ENTRY_EXISTS: "名单已存在",
    ErrorCode.LIST_IMPORT_INVALID: "批量导入校验失败",
    ErrorCode.RULE_CODE_EXISTS: "规则编码已存在",
    ErrorCode.CASE_NOT_FOUND: "案件不存在",
    ErrorCode.CASE_STATUS_INVALID: "案件当前状态不允许该操作",
    ErrorCode.CASE_ACTION_MISMATCH: "动作与案件来源 / 轮次不匹配",
    ErrorCode.BLACKLIST_BATCH_INVALID: "黑名单确认批次不存在或已处理",
    ErrorCode.PENDING_BLACKLIST_CONFIRM: "存在待处理的黑名单确认",
    ErrorCode.UNFINISHED_RECOVERY: "存在未完成的业务恢复",
    ErrorCode.CASE_ARCHIVED: "已归档案件不可操作",
    ErrorCode.REOPEN_OPERATOR_CONFLICT: "重开与认领 / 改判人不得相同",
    ErrorCode.LIST_ENTRY_IMMUTABLE: "名单当前状态不可编辑",
    ErrorCode.UNAUTHORIZED: "未登录或缺少令牌",
    ErrorCode.TOKEN_INVALID: "令牌失效或已过期",
    ErrorCode.ACCOUNT_DISABLED: "账号已停用",
    ErrorCode.INVALID_CREDENTIALS: "用户名或密码错误",
    ErrorCode.FORBIDDEN: "无权限访问该资源",
    ErrorCode.NOT_FOUND: "请求资源不存在",
    ErrorCode.ROUND_CONFLICT: "案件轮次已变化，请刷新后重试",
    ErrorCode.CASE_CLAIMED_BY_OTHER: "案件已被其他审核员认领",
    ErrorCode.EVENT_IN_PROGRESS: "事件正在判定中，请稍后重试",
    ErrorCode.DUPLICATE_ACTION_DIFF_BODY: "同轮次已提交不同处置内容",
    ErrorCode.BLACKLIST_ENTRY_CHANGED: "黑名单条目状态已变化，请刷新后重新确认",
    ErrorCode.VERSION_CONFLICT: "规则或阈值版本冲突",
    ErrorCode.INTERNAL_ERROR: "系统未捕获异常",
    ErrorCode.DB_UNAVAILABLE: "数据库不可用",
    ErrorCode.FALLBACK_WRITE_FAILED: "兜底事务写入失败",
}


def http_status_for_code(code: int) -> int:
    if 30101 <= code <= 30104:
        return 401
    if 50000 <= code < 60000:
        return 500
    return {30201: 403, 30301: 404}.get(code, 200)


class BizError(Exception):
    def __init__(self, code: int, message: str | None = None, data: Any = None):
        self.code = code
        self.message = message or ERROR_MESSAGES.get(code, ERROR_MESSAGES[50001])
        self.data = data
        super().__init__(self.message)


def error_response(request: Request, exc: BizError) -> JSONResponse:
    from core.response import fail

    request.state.code = exc.code
    rid = request.state.request_id
    return JSONResponse(
        content=fail(exc.code, exc.message, rid, exc.data),
        status_code=http_status_for_code(exc.code),
        headers={"X-Request-Id": rid},
    )


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    # 异常正文、堆栈和嵌套异常可能含 SQL、连接参数或凭据。
    logger.error("request_id=%s error=%s", request.state.log_id, type(exc).__name__)
    return error_response(request, BizError(50001))


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(BizError)
    async def business_error(request: Request, exc: BizError):
        return error_response(request, exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # 只使用模型字段名，不序列化 input、ctx 或客户端传来的任意键名。
        location = exc.errors()[0]["loc"]
        field = location[-1] if location else None
        if field in ("score", "conditions", "review_threshold", "reject_threshold") and exc.errors()[0]["type"] != "missing":
            return error_response(request, BizError(10003))
        label = {"username": "用户名", "password": "密码", "file": "文件",
                 "change_reason": "变更原因", "verify_method": "验证方式",
                 "version": "版本号", "reason": "原因"}.get(field, "参数")
        return error_response(request, BizError(10001, label + "缺失或格式非法"))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return error_response(request, BizError(30301 if exc.status_code in (404, 405) else 50001))

    app.add_exception_handler(Exception, unexpected_error)
