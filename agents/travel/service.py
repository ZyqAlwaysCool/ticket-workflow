'''
Description: 
Author: zyq
Date: 2026-02-09 17:53:05
LastEditors: zyq
LastEditTime: 2026-02-28 09:30:34
'''


from __future__ import annotations

from loguru import logger

from agents.travel.repositories.task_repository import TravelTaskRepository
from agents.travel.schemas import (
    TravelCreateRequest,
    TravelDetail,
    TravelQueryResponseData,
    TravelTaskMetadata,
)
from agents.travel.workflow.task_entry import run_travel_task
from core.config.biz_error_codes import (
    TRAVEL_ERROR_TASK_NOT_FOUND,
    get_biz_error_message,
)
from core.tasks.factory import TaskManagerFactory
from core.tasks.models.task_models import (
    BaseTask,
    TaskStatus,
    TaskType,
    generate_task_id,
)


class TravelService:
    def __init__(self):
        queue_backend, storage_backend = TaskManagerFactory.create_default_backends()
        self.queue_backend = queue_backend
        self.storage_backend = storage_backend
        self.repository = TravelTaskRepository(storage_backend)

    async def create_task(self, request: TravelCreateRequest) -> str:
        task_id = generate_task_id(prefix="travel")
        review_rules_payload = [rule.model_dump() for rule in request.review_rules]
        metadata = TravelTaskMetadata(
            ocr_result=request.ocr_result,
            enabled_ocr_preprocess=request.enabled_ocr_preprocess,
            preprocessed_ocr_result=[],
            user_info=request.user_info,
            review_rules=request.review_rules,
        ).model_dump()
        metadata["collection_type"] = "travel"

        task = BaseTask(
            task_id=task_id,
            task_type=TaskType.SINGLE_PROCESSING,
            status=TaskStatus.PENDING,
            metadata=metadata,
        )

        await self.storage_backend.create_task(task)
        queue_task_id = await self.queue_backend.enqueue_task(
            task,
            run_travel_task,
            ocr_result=request.ocr_result,
            enabled_ocr_preprocess=request.enabled_ocr_preprocess,
            user_info=request.user_info.model_dump(),
            review_rules=review_rules_payload,
        )
        await self.storage_backend.update_task_status(
            task_id, TaskStatus.PENDING, queue_task_id=queue_task_id
        )
        logger.info(f"Travel task created: {task_id}")
        return task_id

    async def query_task(
        self, task_id: str
    ) -> tuple[int, str, TravelQueryResponseData]:
        task = await self.repository.get_task(task_id)
        if not task:
            empty_details = [TravelDetail()]
            return (
                TRAVEL_ERROR_TASK_NOT_FOUND,
                get_biz_error_message(TRAVEL_ERROR_TASK_NOT_FOUND),
                TravelQueryResponseData(
                    task_id=task_id,
                    task_status=TaskStatus.FAILED.value,
                    failed_reason=get_biz_error_message(TRAVEL_ERROR_TASK_NOT_FOUND),
                    travel_details=empty_details,
                    travel_outof_standard_desc="",
                ),
            )

        metadata = task.metadata or {}
        travel_details_raw = metadata.get("travel_details", [])
        travel_details = (
            [TravelDetail(**detail) for detail in travel_details_raw]
            if travel_details_raw
            else [TravelDetail()]
        )
        failed_reason = metadata.get("failed_reason", "") or task.error_message or ""
        travel_outof_standard_desc = metadata.get("travel_outof_standard_desc", "")
        task_status = task.status if isinstance(task.status, str) else task.status.value
        data = TravelQueryResponseData(
            task_id=task.task_id,
            task_status=task_status,
            failed_reason=failed_reason,
            travel_details=travel_details,
            travel_outof_standard_desc=travel_outof_standard_desc,
        )
        return 0, "ok", data
