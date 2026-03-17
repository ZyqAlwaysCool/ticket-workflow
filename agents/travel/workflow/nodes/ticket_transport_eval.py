'''
Description: 
Author: zyq
Date: 2026-03-03 16:47:08
LastEditors: zyq
LastEditTime: 2026-03-05 17:10:28
'''


from __future__ import annotations

import json
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import BranchResult, StructuredOCR, TripSegment, UserInfo
from agents.travel.workflow.executors.llm_executor import LLMExecutor
from agents.travel.workflow.utils import format_rules_md


def _build_ticket_eval_structured_ocr_payload(
    structured_ocr: StructuredOCR | None,
) -> dict[str, Any]:
    if structured_ocr is None:
        return {}
    return {
        "items": [
            receipt.model_dump(mode="json") for receipt in structured_ocr.items
        ]
    }


class TicketTransportEvalNode(AsyncNode):
    def __init__(self, executor: LLMExecutor):
        super().__init__()
        self.executor = executor

    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "structured_ocr": shared.get("structured_ocr"),
            "trip_segments": shared.get("trip_segments", []),
            "user_info": shared.get("user_info"),
            "ticket_rules": shared.get("ticket_rules", []),
        }

    async def exec_async(self, inputs: dict[str, Any]) -> BranchResult:
        ticket_rules = inputs.get("ticket_rules", [])
        if not ticket_rules:
            return BranchResult(branch_type="ticket", segment_results=[])

        structured_ocr: StructuredOCR | None = inputs.get("structured_ocr")
        trip_segments: list[TripSegment] = inputs.get("trip_segments", [])
        user_info: UserInfo = inputs["user_info"]
        variables = {
            "STRUCTURED_OCR": json.dumps(
                _build_ticket_eval_structured_ocr_payload(structured_ocr),
                ensure_ascii=False,
            ),
            "TRIP_SEGMENTS": json.dumps(
                [segment.model_dump(mode="json") for segment in trip_segments],
                ensure_ascii=False,
            ),
            "USER_INFO": json.dumps(
                user_info.model_dump(mode="json"), ensure_ascii=False
            ),
            "TICKET_RULES": format_rules_md(ticket_rules),
        }
        result = await self.executor.run("ticket_eval", variables, BranchResult)
        result.branch_type = "ticket"
        return result

    async def post_async(
        self, shared: dict[str, Any], prep_res: Any, exec_res: BranchResult
    ) -> None:
        shared["ticket_branch_result"] = exec_res
        segment_results = exec_res.segment_results
        mismatch_count = sum(
            1
            for result in segment_results
            if any(
                issue.issue_code == "transport_seat_mismatch"
                for issue in result.out_of_standard
            )
        )
        logger.debug(
            "Ticket transport eval result: segments={} mismatch_segments={} total_transport_cost={} total_lodging_cost={}",
            len(segment_results),
            mismatch_count,
            sum((result.transportation_cost for result in segment_results), 0),
            sum((result.lodging_cost for result in segment_results), 0),
        )
