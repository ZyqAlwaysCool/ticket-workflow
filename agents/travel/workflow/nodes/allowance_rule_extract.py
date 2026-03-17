'''
Description: 补助性规则提取
Author: zyq
Date: 2026-02-26 16:02:46
LastEditors: zyq
LastEditTime: 2026-02-27 10:58:38
'''


from __future__ import annotations

import json
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import AllowancePolicy, StructuredOCR, TripSegment, UserInfo
from agents.travel.workflow.executors.llm_executor import LLMExecutor
from agents.travel.workflow.utils import format_rules_md


def _build_destination_candidates(
    trip_segments: list[TripSegment], structured_ocr: StructuredOCR | None
) -> list[str]:
    candidates: list[str] = []
    for segment in trip_segments:
        if segment.travel_from:
            candidates.append(segment.travel_from)
        if segment.travel_to:
            candidates.append(segment.travel_to)
    if structured_ocr:
        for item in structured_ocr.items:
            if item.from_location:
                candidates.append(item.from_location)
            if item.to_location:
                candidates.append(item.to_location)
            if item.lodging_city:
                candidates.append(item.lodging_city)
    seen: set[str] = set()
    unique: list[str] = []
    for candidate in candidates:
        value = candidate.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        unique.append(value)
    return unique


class AllowanceRuleExtractNode(AsyncNode):
    def __init__(self, executor: LLMExecutor):
        super().__init__()
        self.executor = executor

    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        structured_ocr: StructuredOCR | None = shared.get("structured_ocr")
        trip_segments: list[TripSegment] = shared.get("trip_segments", [])
        return {
            "user_info": shared["user_info"],
            "allowance_rules": shared.get("allowance_rules", []),
            "destination_candidates": _build_destination_candidates(
                trip_segments, structured_ocr
            ),
        }

    async def exec_async(self, inputs: dict[str, Any]) -> AllowancePolicy:
        allowance_rules = inputs.get("allowance_rules", [])
        if not allowance_rules:
            return AllowancePolicy()
        user_info: UserInfo = inputs["user_info"]
        variables = {
            "USER_INFO": json.dumps(
                user_info.model_dump(mode="json"), ensure_ascii=False
            ),
            "ALLOWANCE_RULES": format_rules_md(allowance_rules),
            "DESTINATION_CANDIDATES": json.dumps(
                inputs.get("destination_candidates", []), ensure_ascii=False
            ),
        }
        return await self.executor.run(
            "allowance_rule_extract", variables, AllowancePolicy
        )

    async def post_async(
        self, shared: dict[str, Any], prep_res: Any, exec_res: AllowancePolicy
    ) -> None:
        shared["allowance_policy"] = exec_res
        logger.debug(
            "Allowance policy: food_enabled={} ground_enabled={} food_per_day={} ground_per_day={} notes={}",
            exec_res.food_subsidy_enabled,
            exec_res.ground_subsidy_enabled,
            exec_res.food_per_day,
            exec_res.ground_per_day,
            exec_res.notes,
        )
