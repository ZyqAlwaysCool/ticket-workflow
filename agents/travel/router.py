'''
Description: 
Author: zyq
Date: 2026-02-09 17:53:19
LastEditors: zyq
LastEditTime: 2026-02-28 09:30:15
'''

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from loguru import logger

from agents.travel.schemas import (
    TravelCreateRequest,
    TravelCreateResponseData,
)
from agents.travel.service import TravelService
from core.auth.dependencies import require_auth
from core.exceptions import generate_trace_id
from core.schemas import BaseResponse

travel_router = APIRouter(
    prefix="/travel",
    tags=["travel"],
    dependencies=[Depends(require_auth)],
)
travel_service = TravelService()


@travel_router.post(
    "/create",
    summary="创建差旅报销任务",
    description="创建差旅报销任务",
    response_model=BaseResponse,
)
async def create_travel_task(
    request: Request, payload: TravelCreateRequest
) -> BaseResponse:
    trace_id = getattr(request.state, "trace_id", generate_trace_id())
    logger.info(
        f"Travel create request - TraceID: {trace_id} | request: {payload.model_dump()}"
    )
    task_id = await travel_service.create_task(payload)
    data = TravelCreateResponseData(travel_task_id=task_id)
    return BaseResponse.success(data=data.model_dump(), trace_id=trace_id)


@travel_router.get(
    "/query",
    summary="查询差旅报销任务状态",
    description="查询差旅报销任务状态",
    response_model=BaseResponse,
)
async def query_travel_task(
    request: Request,
    task_id: Annotated[str, Query(..., description="Travel task id")],
) -> BaseResponse:
    trace_id = getattr(request.state, "trace_id", generate_trace_id())
    logger.info(f"Travel query request - TraceID: {trace_id} | request: {task_id}")
    code, msg, data = await travel_service.query_task(task_id)
    return BaseResponse(code=code, msg=msg, data=data.model_dump(), trace_id=trace_id)
