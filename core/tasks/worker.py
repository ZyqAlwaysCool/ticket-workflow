'''
Description: ARQ Worker任务处理函数,只负责定义任务处理逻辑,不涉及Worker管理
Author: zyq
Date: 2026-02-09 10:03:36
LastEditors: zyq
LastEditTime: 2026-02-28 09:24:16
'''

import asyncio
import importlib
import inspect
import time
from typing import Any, Dict

from arq.worker import RetryJob
from loguru import logger

from core.logging import reset_task_id, set_task_id

from .models.task_models import TaskResult, TaskStatus
from .registry import task_registry
from core.config.config_center import get_app_config, get_worker_config


def _load_task_modules() -> None:
    app_config = get_app_config()
    for module_path in app_config.task_modules:
        if not module_path:
            continue
        importlib.import_module(module_path)


_load_task_modules()


def _supports_inject_kwarg(func: Any, kwarg_name: str) -> bool:
    signature = inspect.signature(func)
    if kwarg_name in signature.parameters:
        return True
    return any(
        param.kind == inspect.Parameter.VAR_KEYWORD
        for param in signature.parameters.values()
    )


async def process_task(
    ctx,  # 用于接收 ARQ 上下文参数
    task_dict: Dict[str, Any],
    func_name: str,
    args: tuple,
    kwargs: Dict[str, Any],
    **arq_kwargs,  # 接收 ARQ 传递的额外参数
) -> TaskResult:
    """
    通用任务处理函数 - ARQ Worker的统一入口

    Args:
        task_dict: 任务字典数据
        func_name: 要执行的函数名称
        args: 函数位置参数
        kwargs: 函数关键字参数

    Returns:
        任务执行结果
    """
    start_time = time.time()
    task_id = task_dict.get("task_id", "unknown")
    worker_config = get_worker_config()
    retry_jobs = worker_config.retry_jobs
    max_tries = worker_config.max_tries
    job_try = ctx.get("job_try", 1) if isinstance(ctx, dict) else 1
    task_token = set_task_id(str(task_id))

    try:
        logger.info(f"Processing task: {task_id} | Function: {func_name}")

        # 动态导入并执行业务函数
        func = _get_business_function(func_name)

        # 将 task_id 添加到 kwargs 并传递给业务函数
        kwargs["task_id"] = task_id
        if _supports_inject_kwarg(func, "task_retry_context"):
            kwargs["task_retry_context"] = {
                "job_try": job_try,
                "max_tries": max_tries,
                "retry_jobs": retry_jobs,
            }

        # 执行业务函数
        if asyncio.iscoroutinefunction(func):
            result = await func(*args, **kwargs)
        else:
            result = func(*args, **kwargs)

        execution_time = time.time() - start_time
        logger.info(f"Task completed: {task_id} in {execution_time:.2f}s")

        return TaskResult(
            task_id=task_id,
            status=TaskStatus.COMPLETED,
            result_data=result,
            execution_time=execution_time,
        )

    except Exception as e:
        execution_time = time.time() - start_time
        should_retry = retry_jobs and job_try <= max_tries

        if should_retry:
            logger.warning(
                "Task failed: {} after {:.2f}s - {} | retrying ({}/{})",
                task_id,
                execution_time,
                str(e),
                job_try,
                max_tries,
            )
            raise RetryJob() from e

        logger.error(
            "Task failed: {} after {:.2f}s - {} | no retry",
            task_id,
            execution_time,
            str(e),
        )
        raise
    finally:
        reset_task_id(task_token)


def _get_business_function(func_name: str):
    """
    通过注册表获取业务函数 - 完全通用，无业务侵入

    Args:
        func_name: 函数名称

    Returns:
        业务函数对象

    Raises:
        ValueError: 函数未注册时抛出
    """
    try:
        return task_registry.get(func_name)
    except ValueError as e:
        logger.error(
            f"Task function not found: {func_name}. Available functions: {list(task_registry._functions.keys())}"
        )
        raise e
