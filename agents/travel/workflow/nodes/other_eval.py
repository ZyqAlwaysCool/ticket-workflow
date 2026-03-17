'''
Description: 
Author: zyq
Date: 2026-03-02 15:38:35
LastEditors: zyq
LastEditTime: 2026-03-04 16:31:06
'''


from __future__ import annotations

import json
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import BranchResult, StructuredOCR, TripSegment, UserInfo
from agents.travel.workflow.executors.llm_executor import LLMExecutor
from agents.travel.workflow.utils import format_rules_md
from core.logging import get_task_id


class OtherEvalNode(AsyncNode):
    def __init__(self, executor: LLMExecutor):
        super().__init__()
        self.executor = executor

    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "structured_ocr": shared.get("structured_ocr"),
            "trip_segments": shared.get("trip_segments", []),
            "user_info": shared.get("user_info"),
            "other_rules": shared.get("other_rules", []),
        }

    async def exec_async(self, inputs: dict[str, Any]) -> BranchResult:
        other_rules = inputs.get("other_rules", [])
        if not other_rules:
            return BranchResult(branch_type="other", segment_results=[])

        structured_ocr: StructuredOCR | None = inputs.get("structured_ocr")
        trip_segments: list[TripSegment] = inputs.get("trip_segments", [])
        user_info: UserInfo = inputs["user_info"]
        variables = {
            "STRUCTURED_OCR": json.dumps(
                structured_ocr.model_dump(mode="json") if structured_ocr else {},
                ensure_ascii=False,
            ),
            "TRIP_SEGMENTS": json.dumps(
                [segment.model_dump(mode="json") for segment in trip_segments],
                ensure_ascii=False,
            ),
            "USER_INFO": json.dumps(
                user_info.model_dump(mode="json"), ensure_ascii=False
            ),
            "OTHER_RULES": format_rules_md(other_rules),
        }
        prompt_name = "other_eval"
        try:
            result = await self.executor.run(prompt_name, variables, BranchResult)
            result.branch_type = "other"
            return result
        except Exception as exc:
            logger.warning(
                "Other eval fallback to empty result: task_id={} prompt_name={} error_type={} error_message={}",
                get_task_id(),
                prompt_name,
                type(exc).__name__,
                str(exc),
            )
            return BranchResult(branch_type="other", segment_results=[])

    async def post_async(
        self, shared: dict[str, Any], prep_res: Any, exec_res: BranchResult
    ) -> None:
        shared["other_branch_result"] = exec_res
        segment_results = exec_res.segment_results
        logger.debug(
            "Other eval result: segments={} total_other_items={}",
            len(segment_results),
            sum(len(result.other_cost_items) for result in segment_results),
        )
