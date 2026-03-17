'''
Description: 
Author: zyq
Date: 2026-03-03 16:48:33
LastEditors: zyq
LastEditTime: 2026-03-04 11:18:54
'''

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from typing import Any

from pocketflow import AsyncNode

from agents.travel.schemas import (
    BranchResult,
    LodgingTimelineResult,
    NeedCheckedItem,
    ReceiptItem,
    StructuredOCR,
    TravelDetail,
    TripSegment,
)

_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y年%m月%d日 %H:%M",
    "%Y年%m月%d日",
)
_TRANSPORT_SUFFIXES = (
    "东站",
    "西站",
    "南站",
    "北站",
    "站",
    "机场",
    "航站楼",
    "T1",
    "T2",
)
_CITY_PATTERN = re.compile(r"([\u4e00-\u9fa5]{2,12}(?:市|县))")
_CITY_CONFIDENCE_THRESHOLD = 0.6


def _parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None

def _canonical_city_name(raw: str) -> str:
    # 归一化城市名
    source = (raw or "").strip().replace(" ", "")
    if not source:
        return ""
    city_match = _CITY_PATTERN.search(source)
    if city_match:
        return city_match.group(1)
    value = source
    for suffix in _TRANSPORT_SUFFIXES:
        if value.endswith(suffix):
            value = value[: -len(suffix)]
            break
    if value.endswith(("东", "西", "南", "北")) and len(value) > 2:
        value = value[:-1]
    if not value:
        return ""
    if value.endswith(("市", "县")):
        return value
    return f"{value}市"


def _segment_points(
    trip_segments: list[TripSegment],
) -> list[tuple[int, datetime, TripSegment]]:
    points: list[tuple[int, datetime, TripSegment]] = []
    for segment in trip_segments:
        point_dt = _parse_datetime(segment.travel_from_time) or _parse_datetime(
            segment.travel_to_time
        )
        if point_dt is None:
            continue
        points.append((segment.segment_index, point_dt, segment))
    points.sort(key=lambda x: (x[1], x[0]))
    return points


def _clean_location(value: str) -> str:
    return (value or "").strip().replace(" ", "")


def _apply_location_overrides(
    trip_segments: list[TripSegment],
    location_mapping_overrides: dict[int, dict[str, str]],
) -> list[TripSegment]:
    normalized_segments: list[TripSegment] = []
    for segment in trip_segments:
        override = location_mapping_overrides.get(segment.segment_index, {})
        if not override:
            normalized_segments.append(segment)
            continue

        # 仅用于住宿归属的匹配视图，不改动原始分段对象。
        copied_segment = segment.model_copy(deep=True)
        mapped_from = _clean_location(override.get("travel_from", ""))
        mapped_to = _clean_location(override.get("travel_to", ""))
        if mapped_from:
            copied_segment.travel_from = mapped_from
        if mapped_to:
            copied_segment.travel_to = mapped_to
        normalized_segments.append(copied_segment)
    return normalized_segments


def _find_prev_next_by_city(
    city_std: str,
    trip_segments: list[TripSegment],
) -> tuple[TripSegment, TripSegment] | None:
    target_city = _canonical_city_name(city_std)
    if not target_city:
        return None
    for index, segment in enumerate(trip_segments):
        if index + 1 >= len(trip_segments):
            continue
        segment_city = _canonical_city_name(segment.travel_to)
        if segment_city != target_city:
            continue
        return segment, trip_segments[index + 1]
    return None


def _find_prev_next_by_datetime(
    item_dt: datetime,
    points: list[tuple[int, datetime, TripSegment]],
    trip_segments: list[TripSegment],
) -> tuple[TripSegment, TripSegment] | None:
    if not points:
        return None

    start_dt = points[0][1]
    end_dt = points[-1][1]
    if item_dt < start_dt or item_dt > end_dt:
        return None

    previous: TripSegment | None = None
    for _, point_dt, segment in points:
        if point_dt <= item_dt:
            previous = segment
            continue
        break

    if previous is None:
        previous = points[0][2]

    next_segment: TripSegment | None = None
    for segment in trip_segments:
        if segment.segment_index == previous.segment_index + 1:
            next_segment = segment
            break

    if next_segment is None:
        return None
    return previous, next_segment


def _build_in_range_detail(
    *,
    display_city: str,
    previous: TripSegment,
    next_segment: TripSegment,
    nights: int,
    amount: Decimal,
) -> TravelDetail:
    return TravelDetail(
        travel_from=display_city,
        travel_from_time=previous.travel_to_time,
        travel_to=display_city,
        travel_to_time=next_segment.travel_from_time,
        ticket_type="lodging",
        travel_transportation_type="住宿",
        travel_transportation_cost=Decimal("0"),
        travel_days=0,
        lodging_days=nights,
        lodging_cost=amount,
        travel_food_cost=Decimal("0"),
        travel_ground_cost=Decimal("0"),
        travel_other_cost=[],
        travel_other_cost_desc="",
        need_checked=[],
        travel_total_cost=amount,
        travel_total_cost_reason="住宿票据独立记录",
    )


def _build_anomaly_detail(
    *,
    hotel_name: str,
    ticket_time: str,
    nights: int,
    amount: Decimal,
    item: ReceiptItem,
) -> TravelDetail:
    # 异常住宿记录(统一在末尾展示)
    need_checked = NeedCheckedItem(
        key_name="lodging_cost",
        amount=amount,
        need_checked_reason="住宿票据无法确认是否在出差行程内，请人工核验住宿天数与住宿金额",
        rule_refs=[],
        evidence=[
            f"hotel_name={hotel_name or 'empty'}",
            f"ticket_time={ticket_time or 'empty'}",
            f"lodging_days={nights}",
            f"lodging_city_std={item.lodging_city_std or 'empty'}",
            f"lodging_city_source={item.lodging_city_source or 'none'}",
            f"lodging_date_source={item.lodging_date_source or 'none'}",
        ],
    )
    return TravelDetail(
        travel_from=hotel_name,
        travel_from_time=ticket_time,
        travel_to="",
        travel_to_time="",
        ticket_type="lodging",
        travel_transportation_type="住宿",
        travel_transportation_cost=Decimal("0"),
        travel_days=0,
        lodging_days=nights,
        lodging_cost=amount,
        travel_food_cost=Decimal("0"),
        travel_ground_cost=Decimal("0"),
        travel_other_cost=[],
        travel_other_cost_desc="",
        need_checked=[need_checked],
        travel_total_cost=amount,
        travel_total_cost_reason="住宿票据超出或无法定位到出差行程，需人工核验",
    )


def _lodging_item_amount(item: ReceiptItem) -> Decimal:
    for value in (
        item.lodging_hotel_amount,
        item.total_amount,
        item.amount,
        item.fare_amount,
    ):
        amount = Decimal(str(value))
        if amount > 0:
            return amount
    return Decimal("0")


def _lodging_item_nights(item: ReceiptItem) -> int:
    return item.lodging_nights if item.lodging_nights > 0 else 1


def _lodging_item_time(item: ReceiptItem) -> str:
    raw = (item.lodging_invoice_date or item.date or "").strip()
    if not raw:
        return ""
    # 开票日期只有年月日时，补齐为当天零点，便于与交通分段做时刻级比较。
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return f"{raw} 00:00"
    parsed = _parse_datetime(raw)
    if parsed is None:
        return raw
    return parsed.strftime("%Y-%m-%d %H:%M")


def _lodging_display_name(item: ReceiptItem) -> str:
    return (
        item.lodging_hotel_name or item.description or item.lodging_city or "住宿票据"
    ).strip()


def _lodging_city_from_fact(item: ReceiptItem) -> str:
    city = _canonical_city_name(item.lodging_city_std)
    if not city:
        return ""
    if float(item.lodging_city_confidence or 0.0) < _CITY_CONFIDENCE_THRESHOLD:
        return ""
    return city


class TicketLodgingTimelineBuildNode(AsyncNode):
    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "structured_ocr": shared.get("structured_ocr"),
            "trip_segments": shared.get("trip_segments", []),
            "location_mapping_overrides": shared.get("location_mapping_overrides", {}),
            "ticket_branch_result": shared.get("ticket_branch_result"),
        }

    async def exec_async(self, inputs: dict[str, Any]) -> LodgingTimelineResult:
        structured_ocr: StructuredOCR | None = inputs.get("structured_ocr")
        trip_segments: list[TripSegment] = inputs.get("trip_segments", [])
        location_mapping_overrides: dict[int, dict[str, str]] = inputs.get(
            "location_mapping_overrides", {}
        )
        ticket_branch_result = inputs.get("ticket_branch_result")

        if isinstance(ticket_branch_result, BranchResult):
            # 住宿已独立为时间轴记录，交通分段中的住宿金额统一清零。
            for segment_result in ticket_branch_result.segment_results:
                segment_result.lodging_cost = Decimal("0")
                segment_result.lodging_nights = 0

        if not structured_ocr or not trip_segments:
            return LodgingTimelineResult(in_range_details=[], anomaly_details=[])

        lodging_items = [
            item for item in structured_ocr.items if item.category == "lodging"
        ]
        if not lodging_items:
            return LodgingTimelineResult(in_range_details=[], anomaly_details=[])

        # 住宿归属使用归一化地点视图，解决“机场/车站”与“城市名”不一致的问题。
        matching_trip_segments = _apply_location_overrides(
            trip_segments, location_mapping_overrides
        )
        points = _segment_points(matching_trip_segments)
        in_range_details: list[TravelDetail] = []
        anomaly_details: list[TravelDetail] = []

        for item in lodging_items:
            amount = _lodging_item_amount(item)
            nights = _lodging_item_nights(item)
            ticket_time = _lodging_item_time(item)
            display_name = _lodging_display_name(item)

            # 仅消费上游已提取的规范化城市事实，不在此节点做城市推理。
            city_std = _lodging_city_from_fact(item)
            city_match = _find_prev_next_by_city(city_std, matching_trip_segments)
            if city_match is not None:
                previous, next_segment = city_match
                in_range_details.append(
                    _build_in_range_detail(
                        display_city=city_std,
                        previous=previous,
                        next_segment=next_segment,
                        nights=nights,
                        amount=amount,
                    )
                )
                continue

            # 城市无法定位时，退化为按时刻定位到行程区间。
            ticket_dt = _parse_datetime(ticket_time)
            if ticket_dt is not None:
                date_match = _find_prev_next_by_datetime(
                    ticket_dt, points, matching_trip_segments
                )
                if date_match is not None:
                    previous, next_segment = date_match
                    display_city = _canonical_city_name(previous.travel_to)
                    in_range_details.append(
                        _build_in_range_detail(
                            display_city=display_city,
                            previous=previous,
                            next_segment=next_segment,
                            nights=nights,
                            amount=amount,
                        )
                    )
                    continue

            anomaly_details.append(
                _build_anomaly_detail(
                    hotel_name=display_name,
                    ticket_time=ticket_time,
                    nights=nights,
                    amount=amount,
                    item=item,
                )
            )

        return LodgingTimelineResult(
            in_range_details=in_range_details,
            anomaly_details=anomaly_details,
        )

    async def post_async(
        self,
        shared: dict[str, Any],
        prep_res: Any,
        exec_res: LodgingTimelineResult,
    ) -> None:
        shared["ticket_lodging_in_range_details"] = exec_res.in_range_details
        shared["ticket_lodging_anomaly_details"] = exec_res.anomaly_details
