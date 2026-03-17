'''
Description: 展示时使用, 映射统一格式的出发地/目的地
Author: zyq
Date: 2026-03-03 10:17:08
LastEditors: zyq
LastEditTime: 2026-03-05 16:50:21
'''

from __future__ import annotations

import json
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import LocationNormalizeResult, StructuredOCR, TripSegment
from agents.travel.workflow.executors.llm_executor import LLMExecutor


def _clean_location(value: str) -> str:
    return (value or "").strip().replace(" ", "")


def _build_location_mapping(
    result: LocationNormalizeResult,
    trip_segments: list[TripSegment],
) -> dict[int, dict[str, str]]:
    overrides: dict[int, dict[str, str]] = {}
    segment_count = len(trip_segments)
    if segment_count <= 0:
        return overrides

    for item in result.segment_locations:
        segment_index = item.segment_index
        if segment_index <= 0 or segment_index > segment_count:
            continue

        mapped_from = _clean_location(item.travel_from_mapped)
        mapped_to = _clean_location(item.travel_to_mapped)
        if not mapped_from and not mapped_to:
            continue

        overrides[segment_index] = {
            "travel_from": mapped_from,
            "travel_to": mapped_to,
        }

    return overrides


class LocationNormalizeNode(AsyncNode):
    def __init__(self, executor: LLMExecutor):
        super().__init__()
        self.executor = executor

    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "structured_ocr": shared.get("structured_ocr"),
            "trip_segments": shared.get("trip_segments", []),
        }

    async def exec_async(self, inputs: dict[str, Any]) -> LocationNormalizeResult:
        trip_segments: list[TripSegment] = inputs.get("trip_segments", [])
        if not trip_segments:
            return LocationNormalizeResult(segment_locations=[])

        structured_ocr: StructuredOCR | None = inputs.get("structured_ocr")
        variables = {
            "STRUCTURED_OCR": json.dumps(
                structured_ocr.model_dump(mode="json") if structured_ocr else {},
                ensure_ascii=False,
            ),
            "TRIP_SEGMENTS": json.dumps(
                [segment.model_dump(mode="json") for segment in trip_segments],
                ensure_ascii=False,
            ),
        }
        return await self.executor.run(
            "location_normalize", variables, LocationNormalizeResult
        )

    async def post_async(
        self,
        shared: dict[str, Any],
        prep_res: Any,
        exec_res: LocationNormalizeResult,
    ) -> None:
        trip_segments: list[TripSegment] = shared.get("trip_segments", [])
        overrides = _build_location_mapping(exec_res, trip_segments)
        shared["location_mapping_overrides"] = overrides  # 结构：{segment_index: {"travel_from": "", "travel_to": ""}}
        logger.debug(
            f"Location normalize completed: {exec_res}")
