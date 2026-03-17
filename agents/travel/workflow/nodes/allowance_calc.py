'''
Description: 
Author: zyq
Date: 2026-03-02 15:38:35
LastEditors: zyq
LastEditTime: 2026-03-04 17:57:02
'''


from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import (
    AllowancePolicy,
    BranchResult,
    SegmentCostResult,
    TripSegment,
)

DEFAULT_SUBSIDY_REASON = "补助按相邻票据日期差与出发地标准计算"
RETURN_TRIP_REASON = "返程段补助天数加一"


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


def _normalize_location(value: str) -> str:
    normalized = (value or "").strip().replace(" ", "")
    if not normalized:
        return ""
    for suffix in ("市", "站", "机场", "航站楼", "T1", "T2"):
        if normalized.endswith(suffix):
            normalized = normalized[: -len(suffix)]
            break
    if normalized.endswith(("东", "西", "南", "北")) and len(normalized) > 2:
        normalized = normalized[:-1]
    return normalized


def _is_same_location(left: str, right: str) -> bool:
    left_norm = _normalize_location(left)
    right_norm = _normalize_location(right)
    if not left_norm or not right_norm:
        return False
    return left_norm in right_norm or right_norm in left_norm


def _match_location_standard(
    mapping: dict[str, Decimal], location: str
) -> Decimal | None:
    if not location or not mapping:
        return None
    for key, value in mapping.items():
        if not key:
            continue
        if _is_same_location(key, location):
            return Decimal(str(value))
    return None


def _resolve_departure_date(segment: TripSegment, segment_index: int) -> date | None:
    departure = _parse_datetime(segment.travel_from_time)
    if departure is not None:
        return departure.date()
    fallback = _parse_datetime(segment.travel_to_time)
    if fallback is not None:
        logger.warning(
            "Allowance date fallback used: segment={} field=travel_from_time fallback=travel_to_time value={}",
            segment_index,
            segment.travel_to_time,
        )
        return fallback.date()
    logger.warning(
        "Allowance date missing: segment={} fields=travel_from_time,travel_to_time",
        segment_index,
    )
    return None


def _resolve_arrival_date(segment: TripSegment, segment_index: int) -> date | None:
    arrival = _parse_datetime(segment.travel_to_time)
    if arrival is not None:
        return arrival.date()
    fallback = _parse_datetime(segment.travel_from_time)
    if fallback is not None:
        logger.warning(
            "Allowance date fallback used: segment={} field=travel_to_time fallback=travel_from_time value={}",
            segment_index,
            segment.travel_from_time,
        )
        return fallback.date()
    logger.warning(
        "Allowance date missing: segment={} fields=travel_to_time,travel_from_time",
        segment_index,
    )
    return None


def _resolve_departure_location(segment: TripSegment, segment_index: int) -> str:
    departure = (segment.travel_from or "").strip()
    if departure:
        return departure
    fallback = (segment.travel_to or "").strip()
    if fallback:
        logger.warning(
            "Allowance location fallback used: segment={} field=travel_from fallback=travel_to value={}",
            segment_index,
            fallback,
        )
        return fallback
    logger.warning("Allowance departure location missing: segment={}", segment_index)
    return ""


def _resolve_standard(
    *,
    enabled: bool,
    mapping: dict[str, Decimal],
    default_value: Decimal,
    location: str,
) -> Decimal:
    if not enabled:
        return Decimal("0")
    matched_value = _match_location_standard(mapping, location)
    if matched_value is not None:
        return matched_value
    return Decimal(str(default_value))


def _find_return_segment_indexes(trip_segments: list[TripSegment]) -> set[int]:
    if len(trip_segments) <= 1:
        return set()
    first_segment = trip_segments[0]
    trip_origin = (first_segment.travel_from or first_segment.travel_to or "").strip()
    if not trip_origin:
        logger.warning(
            "Return segment detection skipped: segment=1 fields=travel_from,travel_to missing"
        )
        return set()

    candidates: list[int] = []
    for index, segment in enumerate(trip_segments[1:], start=1):
        destination = (segment.travel_to or segment.travel_from or "").strip()
        if not destination:
            continue
        if _is_same_location(destination, trip_origin):
            candidates.append(index)
    if not candidates:
        return set()
    # 新规则下仅最后一个回到起点的分段视为返程段。
    return {candidates[-1]}


def _build_segment_results(
    trip_segments: list[TripSegment], policy: AllowancePolicy
) -> list[SegmentCostResult]:
    return_segment_indexes = _find_return_segment_indexes(trip_segments)
    results: list[SegmentCostResult] = []

    for index, segment in enumerate(trip_segments):
        segment_index = index + 1

        # 第一张交通票据前不存在上一张票据，补助固定为0。
        if index == 0:
            days = 0
        else:
            current_departure = _resolve_departure_date(segment, segment_index) # 当前行程段的出发日期
            previous_arrival = _resolve_arrival_date(
                trip_segments[index - 1], segment_index - 1
            ) # 上一张行程段的到达日期
            if current_departure is None or previous_arrival is None:
                logger.warning(
                    "Allowance day fallback to zero: segment={} current_departure={} previous_arrival={}",
                    segment_index,
                    current_departure,
                    previous_arrival,
                )
                days = 0
            else:
                day_delta = (current_departure - previous_arrival).days
                if day_delta < 0:
                    logger.warning(
                        "Negative allowance days detected, fallback to zero: segment={} current_departure={} previous_arrival={} day_delta={}",
                        segment_index,
                        current_departure.isoformat(),
                        previous_arrival.isoformat(),
                        day_delta,
                    )
                    day_delta = 0
                days = day_delta

        # 返程段在日期差基础上补1天。
        is_return_segment = index in return_segment_indexes
        if is_return_segment:
            days += 1

        departure_location = _resolve_departure_location(segment, segment_index)
        food_standard = _resolve_standard(
            enabled=policy.food_subsidy_enabled,
            mapping=policy.food_per_day_by_location,
            default_value=policy.food_per_day,
            location=departure_location,
        )
        ground_standard = _resolve_standard(
            enabled=policy.ground_subsidy_enabled,
            mapping=policy.ground_per_day_by_location,
            default_value=policy.ground_per_day,
            location=departure_location,
        )

        reasons: list[str] = []
        if days > 0:
            reasons.append(DEFAULT_SUBSIDY_REASON)
            if is_return_segment:
                reasons.append(RETURN_TRIP_REASON)

        results.append(
            SegmentCostResult(
                segment_index=segment_index,
                allowance_days=days,
                food_cost=food_standard * days,
                ground_cost=ground_standard * days,
                reasons=reasons,
            )
        )

    return results


class AllowanceCalcNode(AsyncNode):
    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "trip_segments": shared.get("trip_segments", []),
            "allowance_policy": shared.get("allowance_policy") or AllowancePolicy(),
        }

    async def exec_async(self, inputs: dict[str, Any]) -> BranchResult:
        trip_segments: list[TripSegment] = inputs.get("trip_segments", [])
        policy: AllowancePolicy = inputs.get("allowance_policy") or AllowancePolicy()
        if not policy.food_subsidy_enabled and not policy.ground_subsidy_enabled:
            # 无补助政策时仍返回与分段对齐的零值结构，保证后续聚合稳定。
            segment_results = [
                SegmentCostResult(segment_index=index + 1)
                for index in range(len(trip_segments))
            ]
            return BranchResult(
                branch_type="allowance",
                segment_results=segment_results,
                daily_subsidies=[],
            )
        # 新规则：补助与交通票据一一关联，按分段直接计算。
        segment_results = _build_segment_results(trip_segments, policy)
        return BranchResult(
            branch_type="allowance",
            segment_results=segment_results,
            daily_subsidies=[],
        )

    async def post_async(
        self, shared: dict[str, Any], prep_res: Any, exec_res: BranchResult
    ) -> None:
        shared["allowance_branch_result"] = exec_res
        total_food = sum(
            (result.food_cost for result in exec_res.segment_results), Decimal("0")
        )
        total_ground = sum(
            (result.ground_cost for result in exec_res.segment_results), Decimal("0")
        )
        logger.debug(
            "Allowance calc result: segments={} daily_subsidies={} total_food={} total_ground={}",
            len(exec_res.segment_results),
            len(exec_res.daily_subsidies),
            total_food,
            total_ground,
        )
