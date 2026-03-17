'''
Description: 全局异常处理和自定义异常定义
Author: zyq
Date: 2026-02-09 10:03:36
LastEditors: zyq
LastEditTime: 2026-02-28 09:34:02
'''

from typing import Any, Dict, Optional
from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse
from loguru import logger
import uuid
from ..config.error_codes import (
    COMMON_ERROR_INTERNAL_ERROR,
    COMMON_ERROR_INVALID_REQUEST_PARAM_ERROR,
    DB_ERROR_SYSTEM_ERROR,
    FILE_ERROR_PREPROCESS_FAILED,
    WORKFLOW_ERROR_EXECUTION_FAILED,
    get_error_message,
)


class BaseBusinessException(Exception):
    """业务异常基类"""

    def __init__(
        self,
        code: int,
        message: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        self.code = code
        self.message = message or get_error_message(code)
        self.details = details or {}
        super().__init__(self.message)


class FileProcessException(BaseBusinessException):
    """文件处理异常"""

    def __init__(
        self, message: Optional[str] = None, details: Optional[Dict[str, Any]] = None
    ):
        super().__init__(FILE_ERROR_PREPROCESS_FAILED, message, details)


class WorkflowException(BaseBusinessException):
    """工作流执行异常"""

    def __init__(
        self,
        message: Optional[str] = None,
        code: int = WORKFLOW_ERROR_EXECUTION_FAILED,
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(code, message, details)


class DatabaseException(BaseBusinessException):
    """数据库操作异常"""

    def __init__(
        self,
        message: Optional[str] = None,
        code: int = DB_ERROR_SYSTEM_ERROR,
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(code, message, details)


class ValidationException(BaseBusinessException):
    """参数验证异常"""

    def __init__(
        self, message: Optional[str] = None, details: Optional[Dict[str, Any]] = None
    ):
        super().__init__(COMMON_ERROR_INVALID_REQUEST_PARAM_ERROR, message, details)


def generate_trace_id() -> str:
    """生成请求追踪ID"""
    return str(uuid.uuid4())


async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """全局异常处理器"""
    # 获取或生成追踪ID
    trace_id = getattr(request.state, "trace_id", generate_trace_id())

    # 记录异常详情
    logger.error(
        f"Global exception caught - TraceID: {trace_id} | "
        f"Path: {request.url.path} | "
        f"Method: {request.method} | "
        f"Exception: {type(exc).__name__}: {str(exc)} | "
            # 如需在日志输出堆栈信息可取消注释：f"Traceback: {traceback.format_exc()}"
    )

    # 根据异常类型返回不同响应
    if isinstance(exc, BaseBusinessException):
        return JSONResponse(
            status_code=200,  # 业务异常仍返回200
            content={
                "code": exc.code,
                "msg": exc.message,
                "data": "",
                "trace_id": trace_id,
                "details": exc.details,
            },
        )
    elif isinstance(exc, HTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": exc.status_code,
                "msg": exc.detail,
                "data": "",
                "trace_id": trace_id,
            },
        )
    elif isinstance(exc, ValueError):
        return JSONResponse(
            status_code=200,
            content={
                "code": COMMON_ERROR_INVALID_REQUEST_PARAM_ERROR,
                "msg": get_error_message(COMMON_ERROR_INVALID_REQUEST_PARAM_ERROR),
                "data": "",
                "trace_id": trace_id,
                "details": {"error": str(exc)},
            },
        )
    else:
        # 未知异常
        return JSONResponse(
            status_code=500,
            content={
                "code": COMMON_ERROR_INTERNAL_ERROR,
                "msg": get_error_message(COMMON_ERROR_INTERNAL_ERROR),
                "data": "",
                "trace_id": trace_id,
            },
        )


async def business_exception_handler(
    request: Request, exc: BaseBusinessException
) -> JSONResponse:
    """业务异常处理器"""
    trace_id = getattr(request.state, "trace_id", generate_trace_id())

    logger.error(
        f"Business exception - TraceID: {trace_id} | "
        f"Path: {request.url.path} | "
        f"Code: {exc.code} | "
        f"Message: {exc.message} | "
        f"Details: {exc.details}"
    )

    return JSONResponse(
        status_code=200,
        content={
            "code": exc.code,
            "msg": exc.message,
            "data": "",
            "trace_id": trace_id,
            "details": exc.details,
        },
    )
