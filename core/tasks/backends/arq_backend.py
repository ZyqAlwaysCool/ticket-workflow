'''
Description: ARQ异步任务队列后端
Author: zyq
Date: 2026-02-09 10:03:36
LastEditors: zyq
LastEditTime: 2026-02-28 09:37:37
'''


from typing import Dict, List, Optional, Any, Callable
from datetime import timedelta
import redis.asyncio as redis
from arq import create_pool, ArqRedis
from arq.connections import RedisSettings
from arq.jobs import Job
from arq.constants import job_key_prefix
from loguru import logger

from ..base.queue_backend import QueueBackend
from ..models.task_models import BaseTask, TaskResult, TaskStatus


class ARQTaskBackend(QueueBackend):
    """ARQ队列后端实现"""

    def __init__(self, config: Dict[str, Any] = None):
        """
        初始化ARQ后端

        Args:
            config: ARQ配置参数
        """
        self.config = config or {}

        # 从传入的config获取Redis配置
        self.redis_settings = RedisSettings(
            host=self.config.get("redis_host", "127.0.0.1"),
            port=self.config.get("redis_port", 6379),
            database=self.config.get("redis_db", 0),
            password=self.config.get("redis_password"),
            max_connections=self.config.get("max_connections", 10),
        )

        # 队列配置
        self.default_queue_name = self.config.get("default_queue", "arq:queue")
        self.job_timeout = self.config.get("job_timeout", 3600)
        self.keep_result = self.config.get("keep_result", 86400)  # 保留结果24小时

        # 连接池
        self.pool: Optional[ArqRedis] = None
        self.redis_client: Optional[redis.Redis] = None

        logger.info(
            f"ARQ backend init with Redis: {self.redis_settings.host}:{self.redis_settings.port}"
        )

    async def _ensure_connection(self):
        """确保Redis连接池已初始化"""
        if self.pool is None:
            self.pool = await create_pool(
                self.redis_settings, default_queue_name=self.default_queue_name
            )
            self.redis_client = redis.Redis(
                host=self.redis_settings.host,
                port=self.redis_settings.port,
                db=self.redis_settings.database,
                password=self.redis_settings.password,
                max_connections=self.redis_settings.max_connections,
            )
            logger.info(
                "ARQ connection pool created",
            )

    async def enqueue_task(
        self, task: BaseTask, func: Callable, *args, **kwargs
    ) -> str:
        """将任务加入队列"""
        try:
            await self._ensure_connection()

            # 设置任务参数
            job_kwargs = {
                "job_timeout": timedelta(seconds=task.timeout),
                "keep_result": timedelta(seconds=self.keep_result),
                "job_id": task.task_id,  # 使用任务ID作为作业ID
            }

            # 需要先在 ARQ 注册函数，这里使用通用处理函数
            # 实际任务函数和参数通过 job 参数传递
            job = await self.pool.enqueue_job(
                "process_task",  # 通用处理函数名
                task.model_dump(),  # 直接传递task_dict作为第一个位置参数
                func.__name__ if hasattr(func, "__name__") else "anonymous",
                args,
                kwargs,
                **job_kwargs,
            )

            logger.info(
                f"Task enqueued: {task.task_id} -> ARQ job: {job.job_id if job else 'None'}"
            )
            return job.job_id if job else task.task_id

        except Exception as e:
            logger.error(f"Failed to enqueue task {task.task_id}: {str(e)}")
            raise

    async def get_task_status(self, queue_task_id: str) -> Dict[str, Any]:
        """获取队列中任务的执行状态"""
        try:
            await self._ensure_connection()

            # 获取作业信息
            job = Job(queue_task_id, redis=self.pool)
            arq_status = await job.status()

            # 将 ARQ 状态映射到 TaskStatus
            status_mapping = {
                "queued": TaskStatus.PENDING,
                "in_progress": TaskStatus.PROCESSING,
                "complete": TaskStatus.COMPLETED,
                "not_found": TaskStatus.FAILED,
                "deferred": TaskStatus.PENDING,
            }

            task_status = status_mapping.get(arq_status, TaskStatus.PENDING)

            # 返回统一格式的状态信息
            return {
                "queue_task_id": queue_task_id,
                "execution_status": task_status,
                "arq_status": arq_status,
                "queue_type": "arq",
            }

        except Exception as e:
            logger.error(f"Failed to get task status: {str(e)}")
            return {
                "queue_task_id": queue_task_id,
                "execution_status": TaskStatus.FAILED,
                "error": str(e),
                "queue_type": "arq",
            }

    async def get_task_result(self, queue_task_id: str) -> Optional[TaskResult]:
        """获取任务执行结果"""
        try:
            await self._ensure_connection()

            job = Job(queue_task_id, redis=self.pool)
            status = await job.status()

            if status != "complete":
                return None

            # 获取结果
            result = await job.result()
            if isinstance(result, TaskResult):
                return result

            # 如果不是 TaskResult 对象，则构建一个结果对象
            return TaskResult(
                task_id=queue_task_id,
                status=TaskStatus.COMPLETED,
                result_data=result,
                execution_time=None,
            )

        except Exception as e:
            logger.error(f"Failed to get task result: {str(e)}")
            return None

    async def cancel_task(self, queue_task_id: str) -> bool:
        """取消任务执行"""
        try:
            await self._ensure_connection()

            job = Job(queue_task_id, redis=self.pool)
            status = await job.status()

            if status in ["complete", "not_found"]:
                return False

            # 由于 ARQ 没有直接的 cancel 方法，这里通过删除作业实现
            await job.abort()
            logger.info(f"Task cancelled: {queue_task_id}")
            return True

        except Exception as e:
            logger.error(f"Failed to cancel task: {str(e)}")
            return False

    async def get_queue_length(self, queue_name: str = "default") -> int:
        """获取队列长度"""
        try:
            await self._ensure_connection()

            # 队列在 ARQ 中通过 Redis 有序集合存储
            queue_key = (
                self.default_queue_name if queue_name == "default" else queue_name
            )
            length = await self.redis_client.zcard(queue_key)
            return length

        except Exception as e:
            logger.error(f"Failed to get queue length: {str(e)}")
            return 0

    async def get_failed_tasks(self, limit: int = 10) -> List[Dict[str, Any]]:
        """获取失败的任务列表"""
        try:
            await self._ensure_connection()

            failed_tasks = []
            cursor = 0
            scanned_count = 0

            # 使用SCAN代替KEYS，避免阻塞Redis
            while (
                len(failed_tasks) < limit and scanned_count < limit * 10
            ):  # 限制扫描次数
                cursor, keys = await self.redis_client.scan(
                    cursor=cursor,
                    match=f"{job_key_prefix}*",
                    count=100,  # 每次扫描100个key
                )

                # 批量检查key的状态
                pipe = self.redis_client.pipeline()
                for key in keys:
                    pipe.hget(key, "status")
                statuses = await pipe.execute()

                # 收集失败的任务
                for key, status in zip(keys, statuses):
                    if status and status.decode() == "failed":
                        try:
                            job_data = await self.redis_client.hgetall(key)
                            failed_tasks.append(
                                {
                                    "job_id": key.decode().split(":")[-1],
                                    "failed_at": job_data.get(
                                        b"enqueue_time", b""
                                    ).decode(),
                                    "error": job_data.get(b"result", b"").decode(),
                                }
                            )

                            if len(failed_tasks) >= limit:
                                break
                        except Exception:
                            continue

                scanned_count += len(keys)

                # 如果cursor为0，说明扫描完成
                if cursor == 0:
                    break

            return failed_tasks[:limit]

        except Exception as e:
            logger.error(f"Failed to get failed tasks: {str(e)}")
            return []

    async def retry_failed_task(self, queue_task_id: str) -> bool:
        """重试失败的任务"""
        try:
            await self._ensure_connection()

            job = Job(queue_task_id, redis=self.pool)

            # 由于 ARQ 重试机制相对简单，这里提供基础实现
            await job.requeue()
            logger.info(f"Task retried: {queue_task_id}")
            return True

        except Exception as e:
            logger.error(f"Failed to retry task: {str(e)}")
            return False

    async def clear_failed_tasks(self) -> int:
        """清理失败任务"""
        try:
            await self._ensure_connection()

            count = 0
            cursor = 0
            batch_size = 100

            # 使用SCAN代替KEYS，分批处理
            while True:
                cursor, keys = await self.redis_client.scan(
                    cursor=cursor, match=f"{job_key_prefix}*", count=batch_size
                )

                if not keys:
                    if cursor == 0:
                        break
                    continue

                # 批量检查状态
                pipe = self.redis_client.pipeline()
                for key in keys:
                    pipe.hget(key, "status")
                statuses = await pipe.execute()

                # 收集需要删除的失败任务key
                failed_keys = []
                for key, status in zip(keys, statuses):
                    if status and status.decode() == "failed":
                        failed_keys.append(key)

                # 批量删除失败的任务
                if failed_keys:
                    deleted_count = await self.redis_client.delete(*failed_keys)
                    count += deleted_count

                # 如果cursor为0，说明扫描完成
                if cursor == 0:
                    break

            logger.info(f"Cleared {count} failed tasks")
            return count

        except Exception as e:
            logger.error(f"Failed to clear failed tasks: {str(e)}")
            return 0

    async def health_check(self) -> bool:
        """队列健康检查"""
        try:
            await self._ensure_connection()

            # 检查Redis连接
            await self.redis_client.ping()

            # 检查ARQ连接池
            info = await self.pool.ping()

            return info == b"PONG"

        except Exception as e:
            logger.error(f"ARQ health check failed: {str(e)}")
            return False

    async def close(self):
        """关闭连接"""
        if self.pool:
            await self.pool.close()
            self.pool = None

        if self.redis_client:
            await self.redis_client.close()
            self.redis_client = None

        logger.info("ARQ backend connections closed")
