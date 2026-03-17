'''
Description: 
Author: zyq
Date: 2026-02-09 17:52:28
LastEditors: zyq
LastEditTime: 2026-03-11 10:30:23
'''


from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from loguru import logger

from agents.travel.repositories.task_repository import TravelTaskRepository
from agents.travel.schemas import TravelReviewRule, UserInfo
from agents.travel.workflow.flow import TravelWorkflow
from core.tasks.factory import TaskManagerFactory
from core.tasks.models.task_models import TaskStatus
from core.tasks.registry import collection_registry, task_registry


collection_registry.register(
    "travel", "ticket_workflow_travel_tasks", task_id_prefix="travel"
)


def _normalize_transport_type(raw_type: str) -> str:
    if not raw_type:
        return raw_type
    normalized = raw_type
    for token in [
        "一等座",
        "二等座",
        "商务座",
        "特等座",
        "硬座",
        "软卧",
        "硬卧",
        "经济舱",
        "商务舱",
        "头等舱",
        "一等",
        "二等",
    ]:
        normalized = normalized.replace(token, "")
    normalized = normalized.strip()
    if "高铁" in normalized or "动车" in normalized:
        return "火车"
    if "火车" in normalized:
        return "火车"
    if "飞机" in normalized or "航班" in normalized or "机票" in normalized:
        return "飞机"
    if "地铁" in normalized:
        return "地铁"
    if any(
        token in normalized
        for token in ["公交", "大巴", "客车", "汽车", "出租", "打车", "网约车"]
    ):
        return "汽车"
    return normalized


async def run_travel_task(
    ocr_result: list[str],
    enabled_ocr_preprocess: bool,
    user_info: dict[str, Any],
    review_rules: list[dict[str, Any]],
    task_id: str,
    task_retry_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    storage = TaskManagerFactory.create_mongo_storage()
    repository = TravelTaskRepository(storage)
    await repository.update_status(task_id, TaskStatus.PROCESSING)
    logger.info("start travel task. strategy=model")

    try:
        root_dir = Path(__file__).resolve().parents[3]
        workflow = TravelWorkflow(prompt_dir=root_dir / "prompts" / "travel")
        review_rules_models: list[TravelReviewRule] = []
        for rule in review_rules:
            if isinstance(rule, TravelReviewRule):
                review_rules_models.append(rule)
            else:
                review_rules_models.append(TravelReviewRule(**rule))
        (
            structured,
            travel_details,
            outof_standard_desc,
            workflow_metadata,
        ) = await workflow.run(
            ocr_result=ocr_result,
            enabled_ocr_preprocess=enabled_ocr_preprocess,
            user_info=UserInfo(**user_info),
            review_rules=review_rules_models,
        )
        for detail in travel_details:
            detail.travel_transportation_type = _normalize_transport_type(
                detail.travel_transportation_type
            )
        total_cost_sum = sum(
            (detail.travel_total_cost for detail in travel_details), Decimal("0")
        )
        travel_details_payload = [
            detail.model_dump(mode="json") for detail in travel_details
        ]
        await repository.update_metadata_fields(
            task_id,
            fields={
                "travel_details": travel_details_payload,
                "travel_outof_standard_desc": outof_standard_desc,
                "failed_reason": "",
                "structured_ocr": structured.model_dump(mode="json"),
                "preprocessed_ocr_result": workflow_metadata.get(
                    "ocr_preprocessed_results", []
                ),
                "execution_strategy": "model",
                "travel_total_cost_sum": str(total_cost_sum),
            },
            status=TaskStatus.COMPLETED,
        )
        return {
            "travel_details": travel_details_payload,
            "travel_outof_standard_desc": outof_standard_desc,
        }
    except Exception as exc:
        should_retry = False
        if task_retry_context:
            retry_jobs = bool(task_retry_context.get("retry_jobs", False))
            try:
                job_try = int(task_retry_context.get("job_try", 1))
                max_tries = int(task_retry_context.get("max_tries", 0))
            except (TypeError, ValueError):
                job_try = 1
                max_tries = 0
            should_retry = retry_jobs and job_try <= max_tries

        if should_retry:
            logger.warning(
                "Travel task transient failure: task_id={} job_try={} max_tries={} error={}",
                task_id,
                task_retry_context.get("job_try"),
                task_retry_context.get("max_tries"),
                str(exc),
            )
            raise

        logger.error(f"Travel task failed: {task_id} | Error: {str(exc)}")
        await repository.update_metadata_fields(
            task_id,
            fields={"failed_reason": str(exc)},
            status=TaskStatus.FAILED,
            error_message=str(exc),
        )
        raise


task_registry.register("run_travel_task", run_travel_task)
