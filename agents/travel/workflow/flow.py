'''
Description: 
Author: zyq
Date: 2026-03-02 15:38:35
LastEditors: zyq
LastEditTime: 2026-03-11 10:29:46
'''


from __future__ import annotations

from pathlib import Path
from typing import Any

from pocketflow import AsyncFlow

from agents.travel.schemas import (
    StructuredOCR,
    TravelDetail,
    TravelReviewRule,
    UserInfo,
)
from agents.travel.workflow.executors.llm_executor import LLMExecutor
from agents.travel.workflow.nodes.branch_merge import BranchMergeNode
from agents.travel.workflow.nodes.location_normalize import LocationNormalizeNode
from agents.travel.workflow.nodes.ocr_preprocess import OcrPreprocessNode
from agents.travel.workflow.nodes.ocr_struct import OcrStructNode
from agents.travel.workflow.nodes.parallel_eval import ParallelEvalNode
from agents.travel.workflow.nodes.rule_route import RuleRouteNode
from agents.travel.workflow.nodes.trip_split import TripSplitNode


class TravelWorkflow:
    def __init__(self, prompt_dir: Path):
        self.executor = LLMExecutor(prompt_dir=prompt_dir)

    async def run(
        self,
        *,
        ocr_result: list[str],
        enabled_ocr_preprocess: bool,
        user_info: UserInfo,
        review_rules: list[TravelReviewRule],
    ) -> tuple[StructuredOCR, list[TravelDetail], str, dict[str, Any]]:
        shared: dict[str, Any] = {
            "ocr_result": ocr_result,
            "enabled_ocr_preprocess": enabled_ocr_preprocess,
            "user_info": user_info,
            "review_rules": review_rules,
        }

        ocr_preprocess_node = OcrPreprocessNode(self.executor)
        ocr_node = OcrStructNode(self.executor)
        trip_split_node = TripSplitNode(self.executor)
        rule_route_node = RuleRouteNode()
        location_normalize_node = LocationNormalizeNode(self.executor)
        branch_merge_node = BranchMergeNode()
        eval_node = ParallelEvalNode(self.executor)

        (
            ocr_preprocess_node
            >> ocr_node
            >> trip_split_node
            >> rule_route_node
            >> location_normalize_node
            >> eval_node
            >> branch_merge_node
        )

        flow = AsyncFlow(start=ocr_preprocess_node)
        await flow.run_async(shared)

        return (
            shared["structured_ocr"],
            shared.get("travel_details", []),
            shared.get("travel_outof_standard_desc", ""),
            {
                "ocr_raw_results": shared.get("ocr_raw_results", []),
                "ocr_preprocessed_results": shared.get(
                    "ocr_preprocessed_results", []
                ),
            },
        )
