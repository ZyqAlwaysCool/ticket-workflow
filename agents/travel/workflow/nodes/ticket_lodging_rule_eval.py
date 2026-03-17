'''
Description: 住宿票面规则审查
Author: zyq
Date: 2026-03-03 16:48:58
LastEditors: zyq
LastEditTime: 2026-03-04 09:29:54
'''

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import (
    LodgingRuleEvalResult,
    NeedCheckedItem,
    TravelDetail,
    TravelReviewRule,
    UserInfo,
)
from agents.travel.workflow.executors.llm_executor import LLMExecutor
from agents.travel.workflow.utils import format_rules_md


def _build_lodging_over_standard_reason(
    detail: TravelDetail,
    *,
    raw_amount: Decimal,
    approved_amount: Decimal,
) -> str:
    standard_amount = approved_amount
    exceeded_amount = raw_amount - approved_amount
    location = (detail.travel_from or detail.travel_to or "该地").strip()
    return (
        f"住宿原金额{raw_amount}元，{location}住宿标准为{standard_amount}元，"
        f"超标{exceeded_amount}元，按{approved_amount}元报销"
    )


def _is_lodging_cap_reason(reason_text: str) -> bool:
    text = (reason_text or "").strip()
    if not text:
        return False
    if "住宿标准" in text:
        return True
    cap_tokens = ("超标", "报销")
    return all(token in text for token in cap_tokens)


def _merge_lodging_reasons(
    existing_reason: str,
    eval_reasons: list[str],
    fallback_reason: str,
) -> str:
    merged_parts: list[str] = []
    for value in [existing_reason, *eval_reasons]:
        text = (value or "").strip()
        if not text or _is_lodging_cap_reason(text):
            continue
        if text not in merged_parts:
            merged_parts.append(text)
    if fallback_reason and fallback_reason not in merged_parts:
        merged_parts.append(fallback_reason)
    return "；".join(merged_parts)


def _build_lodging_out_of_standard_summary(
    detail: TravelDetail,
    *,
    detail_index: int,
    user_level: str,
    raw_amount: Decimal,
    approved_amount: Decimal,
) -> str:
    location = (detail.travel_from or detail.travel_to or "该地").strip()
    time_range = f"{detail.travel_from_time}至{detail.travel_to_time}".strip("至")
    exceeded_amount = raw_amount - approved_amount
    return (
        f"第{detail_index + 1}条住宿超标（{location}，{time_range}）："
        f"{user_level}住宿标准{approved_amount}元，原金额{raw_amount}元，"
        f"超标{exceeded_amount}元，最终按{approved_amount}元报销"
    )


def _build_lodging_need_checked_reason(
    *,
    raw_amount: Decimal,
    approved_amount: Decimal,
) -> str:
    exceeded_amount = raw_amount - approved_amount
    return (
        f"住宿费用超标，原金额{raw_amount}元，超标{exceeded_amount}元，"
        f"当前按{approved_amount}元报销，需人工复核"
    )


def _append_detail_need_checked(
    detail: TravelDetail,
    item: NeedCheckedItem,
) -> None:
    for existing in detail.need_checked:
        if (
            existing.key_name == item.key_name
            and Decimal(str(existing.amount)) == Decimal(str(item.amount))
            and existing.need_checked_reason == item.need_checked_reason
        ):
            return
    detail.need_checked.append(item)


def _has_detailed_over_standard_message(messages: list[str]) -> bool:
    for message in messages:
        text = (message or "").strip()
        if not text:
            continue
        if "超标" in text and any(token in text for token in ("标准", "按", "原金额")):
            return True
    return False


def _is_lodging_over_standard_message(message: str) -> bool:
    text = (message or "").strip()
    if not text:
        return False
    if "住宿费用超标" in text:
        return True
    return _is_lodging_cap_reason(text)


class TicketLodgingRuleEvalNode(AsyncNode):
    def __init__(self, executor: LLMExecutor | None = None):
        super().__init__()
        self.executor = executor

    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "ticket_lodging_in_range_details": shared.get(
                "ticket_lodging_in_range_details", []
            ),
            "ticket_lodging_anomaly_details": shared.get(
                "ticket_lodging_anomaly_details", []
            ),
            "user_info": shared.get("user_info"),
            "ticket_rules": shared.get("ticket_rules", []),
        }

    async def exec_async(
        self, inputs: dict[str, Any]
    ) -> tuple[list[TravelDetail], list[TravelDetail], list[str]]:
        in_range_details: list[TravelDetail] = inputs.get(
            "ticket_lodging_in_range_details", []
        )
        anomaly_details: list[TravelDetail] = inputs.get(
            "ticket_lodging_anomaly_details", []
        )
        user_info: UserInfo | None = inputs.get("user_info")
        ticket_rules: list[TravelReviewRule] = inputs.get("ticket_rules", [])

        all_details = in_range_details + anomaly_details
        if (
            self.executor is None
            or not all_details
            or user_info is None
            or not ticket_rules
        ):
            return in_range_details, anomaly_details, []

        payload = [
            {
                "detail_index": index,
                "travel_from": detail.travel_from,
                "travel_from_time": detail.travel_from_time,
                "travel_to": detail.travel_to,
                "travel_to_time": detail.travel_to_time,
                "lodging_days": detail.lodging_days,
                "lodging_cost": str(detail.lodging_cost),
            }
            for index, detail in enumerate(all_details)
        ]
        variables = {
            "USER_INFO": json.dumps(
                user_info.model_dump(mode="json"), ensure_ascii=False
            ),
            "TICKET_RULES": format_rules_md(ticket_rules),
            "LODGING_DETAILS": json.dumps(payload, ensure_ascii=False),
        }
        try:
            result = await self.executor.run(
                "lodging_rule_eval", variables, LodgingRuleEvalResult
            )
        except Exception as exc:
            logger.warning("Lodging rule eval failed: {}", str(exc))
            return in_range_details, anomaly_details, []

        out_of_standard_lines: list[str] = []
        for item in result.items:
            if item.detail_index < 0 or item.detail_index >= len(all_details):
                continue
            detail = all_details[item.detail_index]
            raw_amount = Decimal(str(detail.lodging_cost))
            approved_amount = Decimal(str(item.approved_lodging_cost))
            if approved_amount < Decimal("0"):
                approved_amount = Decimal("0")
            if approved_amount > raw_amount:
                approved_amount = raw_amount
            detail.lodging_cost = approved_amount
            detail.travel_total_cost = approved_amount

            cleaned_eval_reasons = [
                reason.strip() for reason in item.reasons if (reason or "").strip()
            ]
            reason_from_eval = "；".join(cleaned_eval_reasons)
            existing_reason = (detail.travel_total_cost_reason or "").strip()
            detail.travel_total_cost_reason = "；".join(
                value for value in [existing_reason, reason_from_eval] if value
            )

            for need_item in item.need_checked_items:
                key_name = need_item.key_name or "lodging_cost"
                _append_detail_need_checked(
                    detail,
                    NeedCheckedItem(
                        key_name=key_name,
                        amount=Decimal(str(need_item.amount)),
                        need_checked_reason=need_item.need_checked_reason,
                        rule_refs=list(need_item.rule_refs),
                        evidence=list(need_item.evidence),
                    )
                )

            existing_messages: list[str] = []
            for issue in item.out_of_standard:
                message = (issue.message or "").strip()
                if not message:
                    continue
                existing_messages.append(message)
                if approved_amount < raw_amount and _is_lodging_over_standard_message(
                    message
                ):
                    continue
                out_of_standard_lines.append(message)

            if approved_amount < raw_amount:
                _append_detail_need_checked(
                    detail,
                    NeedCheckedItem(
                        key_name="lodging_cost",
                        amount=raw_amount,
                        need_checked_reason=_build_lodging_need_checked_reason(
                            raw_amount=raw_amount,
                            approved_amount=approved_amount,
                        ),
                        rule_refs=[],
                        evidence=[
                            f"raw_amount={raw_amount}",
                            f"approved_amount={approved_amount}",
                        ],
                    ),
                )
                fallback_reason = _build_lodging_over_standard_reason(
                    detail,
                    raw_amount=raw_amount,
                    approved_amount=approved_amount,
                )
                # 排障字段保留背景原因，封顶金额说明统一走代码模板，避免模型文案重复或缺金额。
                detail.travel_total_cost_reason = _merge_lodging_reasons(
                    existing_reason,
                    cleaned_eval_reasons,
                    fallback_reason,
                )
                # 用户展示字段固定使用带定位信息的摘要，避免多张住宿同时超标时无法对应到具体票据。
                summary_line = _build_lodging_out_of_standard_summary(
                    detail,
                    detail_index=item.detail_index,
                    user_level=user_info.userlevel,
                    raw_amount=raw_amount,
                    approved_amount=approved_amount,
                )
                if summary_line not in out_of_standard_lines:
                    out_of_standard_lines.append(summary_line)

        in_range_count = len(in_range_details)
        return (
            all_details[:in_range_count],
            all_details[in_range_count:],
            out_of_standard_lines,
        )

    async def post_async(
        self,
        shared: dict[str, Any],
        prep_res: Any,
        exec_res: tuple[list[TravelDetail], list[TravelDetail], list[str]],
    ) -> None:
        in_range_details, anomaly_details, out_of_standard_lines = exec_res
        shared["ticket_lodging_in_range_details"] = in_range_details
        shared["ticket_lodging_anomaly_details"] = anomaly_details
        shared["ticket_lodging_out_of_standard_lines"] = out_of_standard_lines
