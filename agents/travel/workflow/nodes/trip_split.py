'''
Description: 通过LLM拆解具体的行程段
Author: zyq
Date: 2026-03-02 15:38:35
LastEditors: zyq
LastEditTime: 2026-03-09 15:51:08
'''

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from loguru import logger

from pocketflow import AsyncNode

from agents.travel.schemas import StructuredOCR, TripSplitResult, UserInfo
from agents.travel.workflow.executors.llm_executor import LLMExecutor
from agents.travel.workflow.utils import normalize_transport_type

EXPECTED_TRIP_TIME_FORMAT = "%Y-%m-%d %H:%M"


def _is_valid_trip_time_format(value: str) -> bool:
    if not value:
        return False
    try:
        datetime.strptime(value, EXPECTED_TRIP_TIME_FORMAT)
    except ValueError:
        return False
    return True


def _normalize_segment_transport_type(value: str) -> str:
    """归一化行程段的交通方式"""
    normalized = normalize_transport_type(value)
    if normalized == "高铁":
        return "火车"
    return normalized


class TripSplitNode(AsyncNode):
    def __init__(self, executor: LLMExecutor):
        super().__init__()
        self.executor = executor

    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "structured_ocr": shared["structured_ocr"],
            "user_info": shared["user_info"],
        }

    async def exec_async(self, inputs: dict[str, Any]) -> TripSplitResult:
        structured_ocr: StructuredOCR = inputs["structured_ocr"]
        user_info: UserInfo = inputs["user_info"]
        variables = {
            "STRUCTURED_OCR": json.dumps(
                structured_ocr.model_dump(mode="json"), ensure_ascii=False
            ),
            "USER_INFO": json.dumps(
                user_info.model_dump(mode="json"), ensure_ascii=False
            ),
        }
        return await self.executor.run("trip_split", variables, TripSplitResult)

    async def post_async(
        self, shared: dict[str, Any], prep_res: Any, exec_res: TripSplitResult
    ) -> None:
        def _parse_datetime(value: str) -> datetime | None:
            if not value:
                return None
            for fmt in (
                "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M",
                "%Y-%m-%d",
                "%Y年%m月%d日 %H:%M",
                "%Y年%m月%d日",
            ):
                try:
                    return datetime.strptime(value, fmt)
                except ValueError:
                    continue
            return None

        indexed_segments = list(enumerate(exec_res.trip_segments))
        indexed_segments.sort(
            key=lambda item: (
                _parse_datetime(item[1].travel_from_time)
                or _parse_datetime(item[1].travel_to_time)
                or datetime.max,
                item[0],
            )
        )

        sorted_segments = [segment for _, segment in indexed_segments]
        for index, segment in enumerate(sorted_segments, start=1):
            segment.segment_index = index
            segment.travel_transportation_type = _normalize_segment_transport_type(
                segment.travel_transportation_type
            )
            # 交通票据当前仅提供出发时间。
            canonical_time = (
                segment.travel_from_time or segment.travel_to_time
            ).strip()
            segment.travel_from_time = canonical_time
            segment.travel_to_time = canonical_time
            for field_name in ("travel_from_time", "travel_to_time"):
                field_value = getattr(segment, field_name)
                if _is_valid_trip_time_format(field_value):
                    continue
                logger.warning(
                    "Trip segment time format invalid: segment={} field={} value={} expected_format={}",
                    segment.segment_index,
                    field_name,
                    field_value,
                    EXPECTED_TRIP_TIME_FORMAT,
                )

        shared["trip_segments"] = sorted_segments

        for segment in sorted_segments:
            logger.debug(f"trip segments: {segment.model_dump()}")
