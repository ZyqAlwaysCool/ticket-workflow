'''
Description: 
Author: zyq
Date: 2026-03-03 16:47:39
LastEditors: zyq
LastEditTime: 2026-03-10 16:32:44
'''

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import (
    BranchResult,
    NeedCheckedItem,
    ReceiptItem,
    SegmentCostResult,
    StructuredOCR,
    TravelReviewRule,
    TripSegment,
    UserInfo,
)

LOWEST_LEVEL_USER_ALIASES = {"其余人员", "其他人员", "一般人员", "普通人员", "科员"}
HALL_LEVEL_USER_ALIASES = {"厅局级", "厅级", "局级"}
PROVINCIAL_LEVEL_USER_ALIASES = {"省部级", "部级", "省级"}

USER_LEVEL_OTHER = "other"
USER_LEVEL_HALL = "hall"
USER_LEVEL_PROVINCIAL = "provincial"

HIGH_SPEED_SEAT_RANK = {
    "商务座": 4,
    "特等座": 3,
    "一等座": 2,
    "二等座": 1,
}
RULE1_ALLOWED_SEAT_BY_LEVEL = {
    USER_LEVEL_PROVINCIAL: {
        "高铁": "商务座",
        "火车": "软席",
        "飞机": "头等舱",
        "轮船": "一等舱",
    },
    USER_LEVEL_HALL: {
        "高铁": "一等座",
        "火车": "软席",
        "飞机": "经济舱",
        "轮船": "二等舱",
    },
    USER_LEVEL_OTHER: {
        "高铁": "二等座",
        "火车": "硬席",
        "飞机": "经济舱",
        "轮船": "三等舱",
    },
}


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


def _item_date(item: ReceiptItem) -> date | None:
    if not item.date:
        return None
    parsed = _parse_datetime(item.date)
    return parsed.date() if parsed else None


def _segment_date(segment: TripSegment) -> date | None:
    travel_dt = _parse_datetime(segment.travel_from_time)
    if travel_dt is None:
        travel_dt = _parse_datetime(segment.travel_to_time)
    return travel_dt.date() if travel_dt else None


def _normalize_location(value: str) -> str:
    normalized = (value or "").strip().replace(" ", "")
    if not normalized:
        return ""
    for suffix in ("市", "站", "机场", "航站楼", "T1", "T2"):
        if normalized.endswith(suffix):
            normalized = normalized[: -len(suffix)]
    return normalized


def _is_same_location(left: str, right: str) -> bool:
    left_norm = _normalize_location(left)
    right_norm = _normalize_location(right)
    if not left_norm or not right_norm:
        return False
    return left_norm in right_norm or right_norm in left_norm


def _is_same_transport_type(left: str, right: str) -> bool:
    left_norm = (left or "").strip()
    right_norm = (right or "").strip()
    if not left_norm or not right_norm:
        return False
    if left_norm == right_norm:
        return True
    rail_family = {"火车", "高铁"}
    return left_norm in rail_family and right_norm in rail_family


def _is_empty_seat(value: str) -> bool:
    seat = (value or "").strip()
    if not seat:
        return True
    return seat in {"无", "未知", "未识别", "-", "N/A", "n/a"}


def _append_need_checked(
    result: SegmentCostResult,
    *,
    key_name: str,
    amount: Decimal,
    reason: str,
    evidence: list[str] | None = None,
    rule_refs: list[str] | None = None,
) -> None:
    for existing in result.need_checked_items:
        if (
            existing.key_name == key_name
            and existing.need_checked_reason == reason
            and Decimal(str(existing.amount)) == Decimal(str(amount))
        ):
            return
    result.need_checked_items.append(
        NeedCheckedItem(
            key_name=key_name,
            amount=Decimal(str(amount)),
            need_checked_reason=reason,
            rule_refs=rule_refs or [],
            evidence=evidence or [],
        )
    )


def _rule_content(rule: TravelReviewRule | str) -> str:
    if isinstance(rule, TravelReviewRule):
        return rule.rule_content
    return str(rule)


def _normalize_user_level_category(user_level: str) -> str:
    value = (user_level or "").strip()
    if not value:
        return USER_LEVEL_OTHER
    if any(alias in value for alias in PROVINCIAL_LEVEL_USER_ALIASES):
        return USER_LEVEL_PROVINCIAL
    if any(alias in value for alias in HALL_LEVEL_USER_ALIASES):
        return USER_LEVEL_HALL
    return USER_LEVEL_OTHER


def _is_lowest_level_user(user_info: UserInfo | None) -> bool:
    if user_info is None:
        return False
    return (user_info.userlevel or "").strip() in LOWEST_LEVEL_USER_ALIASES


def _lowest_level_air_rule_allows_economy(
    ticket_rules: list[TravelReviewRule | str],
) -> bool:
    for rule in ticket_rules:
        text = _rule_content(rule)
        if "飞机" not in text:
            continue
        for alias in LOWEST_LEVEL_USER_ALIASES:
            if re.search(rf"{alias}\s*[：:]\s*经济舱", text):
                return True
    return False


def _all_matched_are_air_economy(matched: list[ReceiptItem]) -> bool:
    if not matched:
        return False
    return all(
        (item.transport_type or "").strip() == "飞机"
        and (item.seat_class or "").strip() == "经济舱"
        for item in matched
    )


def _is_seat_mismatch_need_checked_item(item: NeedCheckedItem) -> bool:
    reason = (item.need_checked_reason or "").strip()
    if item.key_name != "travel_transportation_cost":
        return False
    if ("座席" not in reason and "座舱" not in reason) or "规则不符" not in reason:
        return False
    return True


def _should_suppress_air_economy_mismatch(
    *,
    matched: list[ReceiptItem],
    user_info: UserInfo | None,
    ticket_rules: list[TravelReviewRule | str],
) -> bool:
    if not _is_lowest_level_user(user_info):
        return False
    if not _lowest_level_air_rule_allows_economy(ticket_rules):
        return False
    return _all_matched_are_air_economy(matched)


def _normalize_transport_type(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if "高铁" in text or "动车" in text:
        return "高铁"
    if "飞机" in text or "航班" in text or "机票" in text:
        return "飞机"
    if "轮船" in text:
        return "轮船"
    if "火车" in text or "列车" in text:
        return "火车"
    return text


def _normalize_seat_class(value: str) -> str:
    seat = (value or "").strip()
    if not seat:
        return ""
    upper_seat = seat.upper()
    if upper_seat in {"B", "H", "K", "L", "M", "Q", "T", "Y"}:
        return "经济舱"
    if upper_seat in {"A", "F"}:
        return "头等舱"
    if "经济" in seat:
        return "经济舱"
    if "公务" in seat:
        return "公务舱"
    if "商务" in seat:
        return "商务舱" if "舱" in seat else "商务座"
    if "头等" in seat:
        return "头等舱"
    if "特等" in seat:
        return "特等座"
    if "一等" in seat:
        return "一等座" if "舱" not in seat else "一等舱"
    if "二等" in seat:
        return "二等座" if "舱" not in seat else "二等舱"
    if "三等" in seat:
        return "三等舱"
    if "高级软卧" in seat:
        return "高级软卧"
    if "软卧" in seat:
        return "软卧"
    if "硬卧" in seat:
        return "硬卧"
    if "软座" in seat:
        return "软座"
    if "硬座" in seat:
        return "硬座"
    if "无座" in seat:
        return "无座"
    return seat


def _resolve_transport_rule_type(transport_type: str, seat_class: str) -> str:
    normalized_transport = _normalize_transport_type(transport_type)
    normalized_seat = _normalize_seat_class(seat_class)
    if normalized_transport == "高铁":
        return "高铁"
    if normalized_transport == "火车" and normalized_seat in HIGH_SPEED_SEAT_RANK:
        return "高铁"
    return normalized_transport


def _get_allowed_seat_class(
    user_info: UserInfo | None,
    transport_type: str,
    seat_class: str,
) -> str:
    if user_info is None:
        return ""
    # 当前公开版固定走模型主链路，这里直接使用内置座席口径映射。
    user_level_category = _normalize_user_level_category(user_info.userlevel)
    rule_transport_type = _resolve_transport_rule_type(transport_type, seat_class)
    return RULE1_ALLOWED_SEAT_BY_LEVEL.get(user_level_category, {}).get(
        rule_transport_type, ""
    )


def _upsert_evidence_value(
    evidence: list[str],
    *,
    key: str,
    value: str,
) -> list[str]:
    prefix = f"{key}="
    cleaned = [item for item in evidence if not item.startswith(prefix)]
    if value:
        cleaned.append(f"{key}={value}")
    return cleaned


def _transport_amount_from_receipt(receipt: ReceiptItem) -> Decimal:
    for value in (receipt.total_amount, receipt.amount, receipt.fare_amount):
        amount = Decimal(str(value))
        if amount > 0:
            return amount
    return Decimal("0")


def _find_transport_receipts_for_segment(
    segment: TripSegment, receipts: list[ReceiptItem]
) -> list[ReceiptItem]:
    """匹配指定行程的交通费用条目"""
    segment_dt = _segment_date(segment)
    matched: list[ReceiptItem] = []
    for receipt in receipts:
        receipt_dt = _item_date(receipt)
        if segment_dt and receipt_dt and segment_dt != receipt_dt:
            continue
        if receipt.from_location and segment.travel_from:
            if not _is_same_location(receipt.from_location, segment.travel_from):
                continue
        if receipt.to_location and segment.travel_to:
            if not _is_same_location(receipt.to_location, segment.travel_to):
                continue
        if receipt.transport_type and segment.travel_transportation_type:
            if not _is_same_transport_type(
                receipt.transport_type, segment.travel_transportation_type
            ):
                continue
        matched.append(receipt)
    return matched


def _mark_transport_need_checked(
    segment_results: list[SegmentCostResult],
    trip_segments: list[TripSegment],
    structured_ocr: StructuredOCR | None,
) -> None:
    if not structured_ocr:
        return
    transport_receipts = [
        item for item in structured_ocr.items if item.category == "transportation"
    ]
    if not transport_receipts:
        return

    segment_map = {segment.segment_index: segment for segment in trip_segments}
    for result in segment_results:
        if Decimal(str(result.transportation_cost)) <= 0:
            continue
        segment = segment_map.get(result.segment_index)
        if segment is None:
            continue
        matched = _find_transport_receipts_for_segment(segment, transport_receipts)
        if not matched:
            continue
        if not all(_is_empty_seat(item.seat_class) for item in matched):
            continue
        # 有金额的交通票据条目, 但缺失了座席信息, 需要校验.
        _append_need_checked(
            result,
            key_name="travel_transportation_cost",
            amount=Decimal(str(result.transportation_cost)),
            reason="交通票据缺少座席信息，需人工确认是否符合规则口径",
            evidence=[
                f"{item.description or '交通票据'} 座席等级={item.seat_class or '空'}"
                for item in matched[:2]
            ],
        )


def _mark_seat_mismatch_need_checked(
    segment_results: list[SegmentCostResult],
    trip_segments: list[TripSegment],
    structured_ocr: StructuredOCR | None,
    user_info: UserInfo | None,
    ticket_rules: list[TravelReviewRule | str],
) -> None:
    if not structured_ocr:
        return

    transport_receipts = [
        item for item in structured_ocr.items if item.category == "transportation"
    ]
    segment_map = {segment.segment_index: segment for segment in trip_segments}

    for result in segment_results:
        mismatch_issues = [
            issue
            for issue in result.out_of_standard
            if issue.issue_code == "transport_seat_mismatch"
        ]
        if not mismatch_issues:
            continue

        matched: list[ReceiptItem] = []
        segment = segment_map.get(result.segment_index)
        if segment is not None:
            matched = _find_transport_receipts_for_segment(segment, transport_receipts)

        if _should_suppress_air_economy_mismatch(matched=matched, user_info=user_info, ticket_rules=ticket_rules,):
            result.out_of_standard = [
                issue
                for issue in result.out_of_standard
                if issue.issue_code != "transport_seat_mismatch"
            ]
            result.need_checked_items = [
                item
                for item in result.need_checked_items
                if not _is_seat_mismatch_need_checked_item(item)
            ]
            # 纠偏因上游把金额/票据依据不足误判为``transport_seat_mismatch``的情况，需要进行纠偏
            logger.warning(
                "Corrected invalid transport_seat_mismatch: segment_index={} user_level={} matched_receipts={} seat_classes={} issue_messages={}",
                result.segment_index,
                user_info.userlevel if user_info else "",
                len(matched),
                [(item.seat_class or "").strip() for item in matched[:2]],
                [
                    issue.message
                    for issue in mismatch_issues
                    if (issue.message or "").strip()
                ],
            )
            continue

        # 座舱不符改为人工复核策略：尽量回填票面原始交通金额，不再自动清零。
        matched_amount = sum(
            (_transport_amount_from_receipt(item) for item in matched), Decimal("0")
        )
        if matched_amount > 0:
            result.transportation_cost = matched_amount

        actual_transport_type = ""
        actual_seat_class = ""
        if matched:
            actual_transport_type = _normalize_transport_type(
                matched[0].transport_type
                or (
                    segment.travel_transportation_type
                    if segment is not None
                    else ""
                )
            )
            actual_seat_class = _normalize_seat_class(matched[0].seat_class)
        elif segment is not None:
            actual_transport_type = _normalize_transport_type(
                segment.travel_transportation_type
            )
        allowed_seat_class = _get_allowed_seat_class(
            user_info,
            actual_transport_type,
            actual_seat_class,
        )

        # 把最终摘要需要的票面座席/允许座席写入 evidence，避免在汇总层重复匹配票据。
        for issue in mismatch_issues:
            issue.evidence = _upsert_evidence_value(
                list(issue.evidence),
                key="transport_type",
                value=actual_transport_type,
            )
            issue.evidence = _upsert_evidence_value(
                issue.evidence,
                key="actual_seat_class",
                value=actual_seat_class,
            )
            issue.evidence = _upsert_evidence_value(
                issue.evidence,
                key="allowed_seat_class",
                value=allowed_seat_class,
            )

        mismatch_evidence: list[str] = [
            f"{item.description or '交通票据'} 座席等级={item.seat_class or '空'}"
            for item in matched[:2]
        ]
        if not mismatch_evidence:
            mismatch_evidence = [
                issue.message for issue in mismatch_issues if (issue.message or "").strip()
            ]

        _append_need_checked(
            result,
            key_name="travel_transportation_cost",
            amount=Decimal(str(result.transportation_cost)),
            reason="交通票据座舱等级与规则不符，需人工复核是否可报销",
            evidence=mismatch_evidence,
        )


class TicketTransportGuardNode(AsyncNode):
    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "ticket_branch_result": shared.get("ticket_branch_result"),
            "structured_ocr": shared.get("structured_ocr"),
            "trip_segments": shared.get("trip_segments", []),
            "user_info": shared.get("user_info"),
            "ticket_rules": shared.get("ticket_rules", []),
        }

    async def exec_async(self, inputs: dict[str, Any]) -> BranchResult:
        result: BranchResult | None = inputs.get("ticket_branch_result")
        if result is None:
            return BranchResult(branch_type="ticket", segment_results=[])
        segment_results = list(result.segment_results)
        trip_segments: list[TripSegment] = inputs.get("trip_segments", [])
        structured_ocr: StructuredOCR | None = inputs.get("structured_ocr")
        user_info: UserInfo | None = inputs.get("user_info")
        ticket_rules: list[TravelReviewRule | str] = inputs.get("ticket_rules", [])

        _mark_seat_mismatch_need_checked(
            segment_results, trip_segments, structured_ocr, user_info, ticket_rules
        )
        _mark_transport_need_checked(segment_results, trip_segments, structured_ocr)

        result.segment_results = segment_results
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
        checked_transport = sum(
            1
            for result in segment_results
            if any(
                item.key_name == "travel_transportation_cost"
                for item in result.need_checked_items
            )
        )
        logger.debug(
            "Ticket transport guard result: segments={} mismatch_segments={} transport_need_checked={}",
            len(segment_results),
            mismatch_count,
            checked_transport,
        )
