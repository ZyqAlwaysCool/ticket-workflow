'''
Description: 
Author: zyq
Date: 2026-02-09 17:50:49
LastEditors: zyq
LastEditTime: 2026-02-28 09:30:41
'''


from __future__ import annotations

from typing import Any

from loguru import logger

from core.tasks.backends.mongo_task_storage import MongoTaskStorage
from core.tasks.models.task_models import BaseTask, TaskStatus, TaskType


class TravelTaskRepository:
    def __init__(self, storage: MongoTaskStorage):
        self.storage = storage

    async def create_task(self, task_id: str, metadata: dict[str, Any]) -> bool:
        task = BaseTask(
            task_id=task_id,
            task_type=TaskType.SINGLE_PROCESSING,
            status=TaskStatus.PENDING,
            metadata=metadata,
        )
        return await self.storage.create_task(task)

    async def get_task(self, task_id: str) -> BaseTask | None:
        return await self.storage.get_task(task_id)

    async def update_status(
        self,
        task_id: str,
        status: TaskStatus,
        *,
        metadata: dict[str, Any] | None = None,
        error_message: str | None = None,
        queue_task_id: str | None = None,
    ) -> bool:
        update_kwargs: dict[str, Any] = {}
        if metadata is not None:
            update_kwargs["metadata"] = metadata
        if error_message is not None:
            update_kwargs["error_message"] = error_message
        if queue_task_id is not None:
            update_kwargs["queue_task_id"] = queue_task_id

        return await self.storage.update_task_status(task_id, status, **update_kwargs)

    async def update_metadata_fields(
        self,
        task_id: str,
        fields: dict[str, Any],
        *,
        status: TaskStatus | None = None,
        error_message: str | None = None,
    ) -> bool:
        task = await self.get_task(task_id)
        if not task:
            logger.warning(f"Task not found for metadata update: {task_id}")
            return False

        metadata = task.metadata or {}
        metadata.update(fields)
        return await self.update_status(
            task_id,
            status or task.status,
            metadata=metadata,
            error_message=error_message,
        )
