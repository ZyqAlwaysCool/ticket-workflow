'''
Description: 
Author: zyq
Date: 2026-03-02 15:38:35
LastEditors: zyq
LastEditTime: 2026-03-04 09:29:22
'''

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from typing import Any, Iterable

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import (
    BranchResult,
    NeedCheckedItem,
    OtherCostItem,
    SegmentCostResult,
    StandardIssue,
    TravelDetail,
    TripSegment,
)


def _default_segment_result(segment_index: int) -> SegmentCostResult:
    return SegmentCostResult(segment_index=segment_index)


def _find_segment_result(
    branch: BranchResult | None, segment_index: int
) -> SegmentCostResult:
    if not branch:
        return _default_segment_result(segment_index)
    for result in branch.segment_results:
        if result.segment_index == segment_index:
            return result
    return _default_segment_result(segment_index)


def _sum_decimal(values: Iterable[Decimal]) -> Decimal:
    total = Decimal("0")
    for value in values:
        total += Decimal(str(value))
    return total


def _format_other_cost_desc(items: list[OtherCostItem]) -> str:
    parts: list[str] = []
    for item in items:
        if not item.include_in_total:
            continue
        name = item.name or "其他费用"
        if any("a" <= char.lower() <= "z" for char in name):
            name = "其他费用"
        parts.append(f"{name}{item.amount}元")
    return "、".join(parts)


def _sanitize_other_items(
    items: list[OtherCostItem],
) -> tuple[list[OtherCostItem], int]:
    keywords = ("燃油", "民航发展基金", "机场建设", "机建", "税费", "附加费")
    filtered = 0
    for item in items:
        name = item.name or ""
        if any(keyword in name for keyword in keywords):
            if item.include_in_total:
                item.include_in_total = False
                filtered += 1
    return items, filtered


def _is_valid_out_of_standard_message(message: str) -> bool:
    text = (message or "").strip()
    if not text:
        return False
    if "不符合" in text:
        return True
    # 仅保留真正异常项，过滤“未超限/符合规则/全额报销”等正常说明。
    normal_markers = (
        "未超限",
        "未超过",
        "符合规则",
        "符合规定",
        "全额报销",
        "不超限",
        "未超标",
        "在标准内",
        "标准内",
    )
    if any(marker in text for marker in normal_markers):
        return False
    abnormal_markers = ("超标", "违规", "不符合", "驳回", "异常")
    if any(marker in text for marker in abnormal_markers):
        return True
    return False


def _format_out_of_standard(
    results: list[SegmentCostResult],
    *,
    excluded_issue_codes: set[str] | None = None,
) -> list[str]:
    excluded_codes = excluded_issue_codes or set()
    lines: list[str] = []
    for result in results:
        for issue in result.out_of_standard:
            if issue.issue_code in excluded_codes:
                continue
            if not _is_valid_out_of_standard_message(issue.message):
                continue
            lines.append(issue.message)
    return lines


def _parse_issue_evidence_map(evidence: list[str]) -> dict[str, str]:
    evidence_map: dict[str, str] = {}
    for item in evidence:
        text = (item or "").strip()
        if "=" not in text:
            continue
        key, value = text.split("=", maxsplit=1)
        key = key.strip()
        value = value.strip()
        if key and value:
            evidence_map[key] = value
    return evidence_map


def _format_route(detail: TravelDetail) -> str:
    travel_from = (detail.travel_from or "").strip()
    travel_to = (detail.travel_to or "").strip()
    if travel_from and travel_to:
        return f"{travel_from}->{travel_to}"
    return travel_from or travel_to or "该行程"


def _build_transport_seat_mismatch_line(
    *,
    detail_index: int,
    detail: TravelDetail,
    issue: StandardIssue,
) -> str:
    evidence_map = _parse_issue_evidence_map(issue.evidence)
    actual_seat_class = (
        evidence_map.get("actual_seat_class") or evidence_map.get("seat_class") or ""
    ).strip()
    allowed_seat_class = (evidence_map.get("allowed_seat_class") or "").strip()
    if not actual_seat_class or not allowed_seat_class:
        return ""
    return (
        f"第{detail_index}条交通费超标（{_format_route(detail)}），"
        f"交通费用是{actual_seat_class}费用，将不予报销，"
        f"需调整为{allowed_seat_class}费用进行报销"
    )


def _normalize_issue_reason(message: str) -> str:
    text = (message or "").strip()
    if not text:
        return ""
    normalized = re.sub(r"^第\d+[条段][^：:]*[：:]\s*", "", text)
    return _normalize_transport_display_text(normalized)


def _normalize_transport_display_text(text: str) -> str:
    normalized = (text or "").strip()
    if not normalized:
        return ""
    normalized = normalized.replace("高铁", "火车")
    normalized = normalized.replace("动车", "火车")
    return normalized


def _parse_decimal_evidence(evidence: list[str], key: str) -> Decimal | None:
    evidence_map = _parse_issue_evidence_map(evidence)
    value = evidence_map.get(key)
    if value is None:
        return None
    try:
        return Decimal(value)
    except Exception:
        return None


def _display_name_for_need_checked(
    detail: TravelDetail,
    item: NeedCheckedItem,
) -> str:
    key_name = item.key_name
    if key_name == "travel_transportation_cost":
        return "交通费"
    if key_name == "lodging_cost":
        return "住宿费"
    if key_name.startswith("travel_other_cost["):
        return "其他费用"
    if detail.ticket_type == "lodging":
        return "住宿费"
    if detail.ticket_type == "transportation":
        return "交通费"
    return "费用"


def _build_lodging_over_standard_line(
    *,
    detail_index: int,
    detail: TravelDetail,
    item: NeedCheckedItem,
) -> str:
    # 住宿超标摘要统一从 need_checked.evidence 回推原金额和调整后金额，确保编号口径与最终明细一致。
    raw_amount = _parse_decimal_evidence(item.evidence, "raw_amount")
    approved_amount = _parse_decimal_evidence(item.evidence, "approved_amount")
    if raw_amount is None or approved_amount is None or approved_amount >= raw_amount:
        return ""
    location = (detail.travel_from or detail.travel_to or "该地").strip()
    time_range = (
        f"{(detail.travel_from_time or '').strip()}至{(detail.travel_to_time or '').strip()}"
    ).strip("至")
    if detail.lodging_days > 0:
        cap_per_day = approved_amount / Decimal(str(detail.lodging_days))
        return (
            f"第{detail_index}条住宿费超标（{location}, {time_range}）："
            f"住宿费用已按照上限为{cap_per_day}元/天进行调整"
        )
    return (
        f"第{detail_index}条住宿费超标（{location}, {time_range}）："
        f"住宿费用已按照上限为{approved_amount}元进行调整"
    )


def _build_need_checked_line(
    *,
    detail_index: int,
    detail: TravelDetail,
    item: NeedCheckedItem,
) -> str:
    reason = (item.need_checked_reason or "").strip()
    if not reason:
        return ""
    item_name = _display_name_for_need_checked(detail, item)
    return f"第{detail_index}条{item_name}存在异常，异常原因：{reason}"


def _build_abnormal_desc(
    *,
    final_details: list[TravelDetail],
    detail_issue_map: dict[int, list[StandardIssue]],
) -> str:
    lines: list[str] = []
    seen_lines: set[str] = set()
    for detail_index, detail in enumerate(final_details, start=1):
        covered_need_checked_fields: set[str] = set()
        # 先处理结构化 issue，再补 need_checked，避免同一事实在最终摘要中重复出现。
        for issue in detail_issue_map.get(id(detail), []):
            if issue.issue_code == "transport_seat_mismatch":
                line = _build_transport_seat_mismatch_line(
                    detail_index=detail_index,
                    detail=detail,
                    issue=issue,
                )
                if line:
                    lines.append(line)
                    seen_lines.add(line)
                    covered_need_checked_fields.add("travel_transportation_cost")
                    continue
                reason = _normalize_issue_reason(issue.message)
                if reason:
                    fallback_line = f"第{detail_index}条交通费存在异常，异常原因：{reason}"
                    if fallback_line not in seen_lines:
                        lines.append(fallback_line)
                        seen_lines.add(fallback_line)
                covered_need_checked_fields.add("travel_transportation_cost")
                continue
            reason = _normalize_issue_reason(issue.message)
            if not reason:
                continue
            line = f"第{detail_index}条费用存在异常，异常原因：{reason}"
            if line in seen_lines:
                continue
            lines.append(line)
            seen_lines.add(line)

        # need_checked 是“异常说明”的主数据源，统一输出为“第 x 条 + 独立换行”。
        for item in detail.need_checked:
            if item.key_name in covered_need_checked_fields:
                continue
            line = ""
            if item.key_name == "lodging_cost":
                line = _build_lodging_over_standard_line(
                    detail_index=detail_index,
                    detail=detail,
                    item=item,
                )
            if line:
                if line not in seen_lines:
                    lines.append(line)
                    seen_lines.add(line)
                covered_need_checked_fields.add(item.key_name)
                continue

            line = _build_need_checked_line(
                detail_index=detail_index,
                detail=detail,
                item=item,
            )
            if not line or line in seen_lines:
                continue
            lines.append(line)
            seen_lines.add(line)
    return "\n".join(lines)


def _normalize_need_checked_key_name(key_name: str) -> str:
    raw = (key_name or "").strip()
    # 模型偶发会输出“key1|key2”占位样式，这里统一取第一个有效字段路径。
    if "|" in raw:
        raw = raw.split("|", maxsplit=1)[0].strip()
    # 向后兼容：将历史字段名统一映射为 lodging_cost。
    if raw in {"travel_days_cost", "lodging_days_cost"}:
        return "lodging_cost"
    lower_raw = raw.lower()
    if raw.startswith("travel_"):
        return raw
    if "other_cost_items[" in raw:
        start = raw.find("other_cost_items[") + len("other_cost_items[")
        end = raw.find("]", start)
        if end > start:
            return f"travel_other_cost[{raw[start:end]}]"
        return "travel_other_cost[0]"
    if "seat_class" in lower_raw or "transport" in lower_raw or "交通" in raw:
        return "travel_transportation_cost"
    if "lodging" in lower_raw or "住宿" in raw:
        return "lodging_cost"
    return "travel_total_cost"


def _default_need_checked_reason(key_name: str) -> str:
    if key_name == "travel_transportation_cost":
        return "该分段交通费用依据不足，需人工复核"
    if key_name == "lodging_cost":
        return "该分段住宿费用依据不足，需人工复核"
    if key_name.startswith("travel_other_cost["):
        return "该分段其他费用依据不足，需人工复核"
    return "该分段金额依据不足，需人工复核"


def _merge_need_checked_items(
    segment_results: list[SegmentCostResult],
    other_items: list[OtherCostItem],
    expected_amounts: dict[str, Decimal],
) -> list[NeedCheckedItem]:
    def _has_key(items: list[NeedCheckedItem], key_name: str) -> bool:
        return any(item.key_name == key_name for item in items)

    merged: list[NeedCheckedItem] = []
    for segment_result in segment_results:
        normalized_items: list[NeedCheckedItem] = []
        for item in segment_result.need_checked_items:
            normalized_key = _normalize_need_checked_key_name(item.key_name)
            normalized_amount = Decimal(str(item.amount))
            expected_amount = expected_amounts.get(normalized_key)
            # 对关键金额字段执行一致性校验：标记金额需与当前分段金额一致。
            if expected_amount is not None and normalized_amount != expected_amount:
                continue
            normalized_items.append(
                NeedCheckedItem(
                    key_name=normalized_key,
                    amount=normalized_amount,
                    need_checked_reason=item.need_checked_reason
                    or _default_need_checked_reason(normalized_key),
                    rule_refs=list(item.rule_refs),
                    evidence=list(item.evidence),
                )
            )
        lodging_cost = Decimal(str(segment_result.lodging_cost))
        if (
            lodging_cost > 0
            and segment_result.lodging_nights <= 0
            and not _has_key(normalized_items, "lodging_cost")
        ):
            normalized_items.append(
                NeedCheckedItem(
                    key_name="lodging_cost",
                    amount=lodging_cost,
                    need_checked_reason="住宿金额已计入但住宿天数缺失，需人工复核",
                    rule_refs=[],
                    evidence=[],
                )
            )
        merged.extend(normalized_items)

    for index, other_item in enumerate(other_items):
        amount = Decimal(str(other_item.amount))
        if other_item.include_in_total and amount > 0 and not other_item.rule_refs:
            other_item.need_checked = True
            if not other_item.need_checked_reason:
                other_item.need_checked_reason = (
                    "计入总额但缺少明确规则依据，需人工复核"
                )
        if not other_item.need_checked:
            continue
        merged.append(
            NeedCheckedItem(
                key_name=f"travel_other_cost[{index}]",
                amount=amount,
                need_checked_reason=other_item.need_checked_reason or "需人工复核",
                rule_refs=list(other_item.rule_refs),
                evidence=[other_item.note] if other_item.note else [],
            )
        )

    deduplicated: list[NeedCheckedItem] = []
    seen: set[tuple[str, str, str]] = set()
    for item in merged:
        key = (item.key_name, item.need_checked_reason, str(item.amount))
        if key in seen:
            continue
        seen.add(key)
        deduplicated.append(item)
    return deduplicated


def _filter_reasons_by_amounts(
    reasons: list[str], *, lodging_cost: Decimal, transportation_cost: Decimal
) -> list[str]:
    filtered: list[str] = []
    for reason in reasons:
        text = (reason or "").strip()
        if not text:
            continue
        # 若分段住宿金额为 0，则清理住宿相关说明，避免“金额为 0 但说明含住宿”的矛盾。
        if lodging_cost <= 0 and "住宿" in text:
            continue
        # 若分段交通金额为 0，则清理交通相关说明。
        if transportation_cost <= 0 and any(
            token in text for token in ("机票", "高铁", "火车", "交通")
        ):
            continue
        filtered.append(text)
    return filtered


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


def _sort_timeline_details(details: list[TravelDetail]) -> list[TravelDetail]:
    indexed_details = list(enumerate(details))
    indexed_details.sort(
        key=lambda item: (
            _parse_datetime(item[1].travel_from_time)
            or _parse_datetime(item[1].travel_to_time)
            or datetime.max,
            # 相同时间戳下，交通记录优先于住宿记录展示。
            1 if item[1].travel_transportation_type == "住宿" else 0,
            item[0],
        )
    )
    return [detail for _, detail in indexed_details]


class BranchMergeNode(AsyncNode):
    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "trip_segments": shared.get("trip_segments", []),
            "ticket_branch_result": shared.get("ticket_branch_result"),
            "allowance_branch_result": shared.get("allowance_branch_result"),
            "other_branch_result": shared.get("other_branch_result"),
            "location_mapping_overrides": shared.get("location_mapping_overrides", {}),
            "ticket_lodging_in_range_details": shared.get(
                "ticket_lodging_in_range_details", []
            ),
            "ticket_lodging_anomaly_details": shared.get(
                "ticket_lodging_anomaly_details", []
            ),
        }

    async def exec_async(
        self, inputs: dict[str, Any]
    ) -> tuple[list[TravelDetail], str]:
        trip_segments: list[TripSegment] = inputs.get("trip_segments", [])
        ticket_branch: BranchResult | None = inputs.get("ticket_branch_result")
        allowance_branch: BranchResult | None = inputs.get("allowance_branch_result")
        other_branch: BranchResult | None = inputs.get("other_branch_result")
        location_mapping_overrides: dict[int, dict[str, str]] = inputs.get(
            "location_mapping_overrides", {}
        )
        ticket_lodging_in_range_details: list[TravelDetail] = inputs.get(
            "ticket_lodging_in_range_details", []
        )
        ticket_lodging_anomaly_details: list[TravelDetail] = inputs.get(
            "ticket_lodging_anomaly_details", []
        )

        transport_details: list[TravelDetail] = []
        detail_issue_map: dict[int, list[StandardIssue]] = {}
        for index, segment in enumerate(trip_segments, start=1):
            ticket_result = _find_segment_result(ticket_branch, index)
            allowance_result = _find_segment_result(allowance_branch, index)
            other_result = _find_segment_result(other_branch, index)
            transportation_cost = _sum_decimal(
                [
                    ticket_result.transportation_cost,
                    allowance_result.transportation_cost,
                    other_result.transportation_cost,
                ]
            )
            # 住宿票据以独立时间线记录输出。
            lodging_cost = Decimal("0")
            food_cost = _sum_decimal(
                [
                    ticket_result.food_cost,
                    allowance_result.food_cost,
                    other_result.food_cost,
                ]
            )
            ground_cost = _sum_decimal(
                [
                    ticket_result.ground_cost,
                    allowance_result.ground_cost,
                    other_result.ground_cost,
                ]
            )
            allowance_days = (
                ticket_result.allowance_days
                + allowance_result.allowance_days
                + other_result.allowance_days
            )
            lodging_nights = 0
            travel_days = allowance_days

            other_items = (
                list(ticket_result.other_cost_items)
                + list(allowance_result.other_cost_items)
                + list(other_result.other_cost_items)
            )
            other_items, filtered_count = _sanitize_other_items(other_items)
            expected_amounts = {
                "travel_transportation_cost": transportation_cost,
                "lodging_cost": lodging_cost,
            }
            need_checked = _merge_need_checked_items(
                [ticket_result, allowance_result, other_result],
                other_items,
                expected_amounts,
            )
            other_total = _sum_decimal(
                [item.amount for item in other_items if item.include_in_total]
            )
            travel_total_cost = _sum_decimal(
                [transportation_cost, lodging_cost, food_cost, ground_cost, other_total]
            )
            reasons = (
                ticket_result.reasons + allowance_result.reasons + other_result.reasons
            )
            filtered_reasons = _filter_reasons_by_amounts(
                reasons,
                lodging_cost=lodging_cost,
                transportation_cost=transportation_cost,
            )
            location_override = location_mapping_overrides.get(index, {})
            display_from = (
                location_override.get("travel_from", "").strip() or segment.travel_from
            )
            display_to = (
                location_override.get("travel_to", "").strip() or segment.travel_to
            )
            detail = TravelDetail(
                travel_from=display_from,
                travel_from_time=segment.travel_from_time,
                travel_to=display_to,
                travel_to_time=segment.travel_to_time,
                ticket_type="transportation",
                travel_transportation_type=segment.travel_transportation_type,
                travel_transportation_cost=transportation_cost,
                travel_days=travel_days,
                lodging_days=lodging_nights,
                lodging_cost=lodging_cost,
                travel_food_cost=food_cost,
                travel_ground_cost=ground_cost,
                travel_other_cost=other_items,
                travel_other_cost_desc=_format_other_cost_desc(other_items),
                need_checked=need_checked,
                travel_total_cost=travel_total_cost,
                travel_total_cost_reason="；".join(filtered_reasons),
            )
            transport_details.append(detail)
            detail_issue_map[id(detail)] = [
                issue
                for issue in (
                    list(ticket_result.out_of_standard)
                    + list(allowance_result.out_of_standard)
                    + list(other_result.out_of_standard)
                )
                if issue.issue_code == "transport_seat_mismatch"
                or _is_valid_out_of_standard_message(issue.message)
            ]
            if filtered_count > 0:
                logger.debug(
                    "Branch merge filtered transport fee items: segment_index={} filtered_items={}",
                    index,
                    filtered_count,
                )

        timeline_details = _sort_timeline_details(
            transport_details + ticket_lodging_in_range_details
        )
        final_details = timeline_details + ticket_lodging_anomaly_details
        # 最终异常说明只以 final_details 为编号来源，保证交通/住宿混排后“第 x 条”不乱序。
        abnormal_desc = _build_abnormal_desc(
            final_details=final_details,
            detail_issue_map=detail_issue_map,
        )
        return final_details, abnormal_desc

    async def post_async(
        self,
        shared: dict[str, Any],
        prep_res: Any,
        exec_res: tuple[list[TravelDetail], str],
    ) -> None:
        travel_details, out_of_standard_desc = exec_res
        shared["travel_details"] = travel_details
        shared["travel_outof_standard_desc"] = out_of_standard_desc
        total_cost = sum(
            (detail.travel_total_cost for detail in travel_details), Decimal("0")
        )
        logger.debug(
            "Branch merge result: segments={} total_cost={} out_of_standard_lines={}",
            len(travel_details),
            total_cost,
            len([line for line in out_of_standard_desc.splitlines() if line.strip()]),
        )
