'''
Description: 
Author: zyq
Date: 2026-03-02 15:38:35
LastEditors: zyq
LastEditTime: 2026-03-04 09:29:44
'''


from __future__ import annotations

import asyncio
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import AllowancePolicy, BranchResult
from agents.travel.workflow.executors.llm_executor import LLMExecutor
from agents.travel.workflow.nodes.allowance_calc import AllowanceCalcNode
from agents.travel.workflow.nodes.allowance_rule_extract import AllowanceRuleExtractNode
from agents.travel.workflow.nodes.other_eval import OtherEvalNode
from agents.travel.workflow.nodes.ticket_lodging_rule_eval import (
    TicketLodgingRuleEvalNode,
)
from agents.travel.workflow.nodes.ticket_lodging_timeline_build import (
    TicketLodgingTimelineBuildNode,
)
from agents.travel.workflow.nodes.ticket_transport_eval import TicketTransportEvalNode
from agents.travel.workflow.nodes.ticket_transport_guard import (
    TicketTransportGuardNode,
)


class ParallelEvalNode(AsyncNode):
    def __init__(self, executor: LLMExecutor):
        super().__init__()
        self.executor = executor

    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "structured_ocr": shared.get("structured_ocr"),
            "trip_segments": shared.get("trip_segments", []),
            # 住宿归属会消费归一化地点映射，避免机场/车站别名造成城市匹配失败。
            "location_mapping_overrides": shared.get("location_mapping_overrides", {}),
            "user_info": shared.get("user_info"),
            "ticket_rules": shared.get("ticket_rules", []),
            "allowance_rules": shared.get("allowance_rules", []),
            "other_rules": shared.get("other_rules", []),
        }

    async def _run_ticket_branch(self, inputs: dict[str, Any]) -> dict[str, Any]:
        branch_shared: dict[str, Any] = {
            "structured_ocr": inputs.get("structured_ocr"),
            "trip_segments": inputs.get("trip_segments", []),
            "location_mapping_overrides": inputs.get("location_mapping_overrides", {}),
            "user_info": inputs.get("user_info"),
            "ticket_rules": inputs.get("ticket_rules", []),
        }
        transport_eval_node = TicketTransportEvalNode(self.executor)
        transport_guard_node = TicketTransportGuardNode()
        lodging_timeline_build_node = TicketLodgingTimelineBuildNode()
        lodging_rule_eval_node = TicketLodgingRuleEvalNode(self.executor)

        await transport_eval_node.run_async(branch_shared)
        await transport_guard_node.run_async(branch_shared)
        await lodging_timeline_build_node.run_async(branch_shared)
        await lodging_rule_eval_node.run_async(branch_shared)

        result = branch_shared.get("ticket_branch_result")
        if not isinstance(result, BranchResult):
            result = BranchResult(branch_type="ticket", segment_results=[])
        return {
            "ticket_branch_result": result,
            "ticket_lodging_in_range_details": branch_shared.get(
                "ticket_lodging_in_range_details", []
            ),
            "ticket_lodging_anomaly_details": branch_shared.get(
                "ticket_lodging_anomaly_details", []
            ),
            "ticket_lodging_out_of_standard_lines": branch_shared.get(
                "ticket_lodging_out_of_standard_lines", []
            ),
        }

    async def _run_allowance_branch(
        self, inputs: dict[str, Any]
    ) -> tuple[AllowancePolicy, BranchResult]:
        branch_shared: dict[str, Any] = {
            "structured_ocr": inputs.get("structured_ocr"),
            "trip_segments": inputs.get("trip_segments", []),
            "user_info": inputs.get("user_info"),
            "allowance_rules": inputs.get("allowance_rules", []),
        }
        allowance_rule_extract_node = AllowanceRuleExtractNode(self.executor)
        allowance_calc_node = AllowanceCalcNode()
        await allowance_rule_extract_node.run_async(branch_shared)
        await allowance_calc_node.run_async(branch_shared)

        allowance_policy = branch_shared.get("allowance_policy")
        allowance_result = branch_shared.get("allowance_branch_result")
        if not isinstance(allowance_policy, AllowancePolicy):
            allowance_policy = AllowancePolicy()
        if not isinstance(allowance_result, BranchResult):
            allowance_result = BranchResult(branch_type="allowance", segment_results=[])
        return allowance_policy, allowance_result

    async def _run_other_branch(self, inputs: dict[str, Any]) -> BranchResult:
        branch_shared: dict[str, Any] = {
            "structured_ocr": inputs.get("structured_ocr"),
            "trip_segments": inputs.get("trip_segments", []),
            "user_info": inputs.get("user_info"),
            "other_rules": inputs.get("other_rules", []),
        }
        other_eval_node = OtherEvalNode(self.executor)
        await other_eval_node.run_async(branch_shared)

        result = branch_shared.get("other_branch_result")
        if isinstance(result, BranchResult):
            return result
        return BranchResult(branch_type="other", segment_results=[])

    async def exec_async(self, inputs: dict[str, Any]) -> dict[str, Any]:
        ticket_payload, allowance_payload, other_result = await asyncio.gather(
            self._run_ticket_branch(inputs),
            self._run_allowance_branch(inputs),
            self._run_other_branch(inputs),
        )
        allowance_policy, allowance_result = allowance_payload
        ticket_result = ticket_payload.get("ticket_branch_result")
        if not isinstance(ticket_result, BranchResult):
            ticket_result = BranchResult(branch_type="ticket", segment_results=[])
        return {
            "ticket_branch_result": ticket_result,
            "ticket_lodging_in_range_details": ticket_payload.get(
                "ticket_lodging_in_range_details", []
            ),
            "ticket_lodging_anomaly_details": ticket_payload.get(
                "ticket_lodging_anomaly_details", []
            ),
            "ticket_lodging_out_of_standard_lines": ticket_payload.get(
                "ticket_lodging_out_of_standard_lines", []
            ),
            "allowance_policy": allowance_policy,
            "allowance_branch_result": allowance_result,
            "other_branch_result": other_result,
        }

    async def post_async(
        self, shared: dict[str, Any], prep_res: Any, exec_res: dict[str, Any]
    ) -> None:
        shared.update(exec_res)

        ticket_result = exec_res.get("ticket_branch_result")
        allowance_result = exec_res.get("allowance_branch_result")
        other_result = exec_res.get("other_branch_result")

        ticket_segments = (
            len(ticket_result.segment_results)
            if isinstance(ticket_result, BranchResult)
            else 0
        )
        allowance_segments = (
            len(allowance_result.segment_results)
            if isinstance(allowance_result, BranchResult)
            else 0
        )
        other_segments = (
            len(other_result.segment_results)
            if isinstance(other_result, BranchResult)
            else 0
        )
        logger.info(
            "Parallel eval done: ticket_segments={} allowance_segments={} other_segments={}",
            ticket_segments,
            allowance_segments,
            other_segments,
        )
