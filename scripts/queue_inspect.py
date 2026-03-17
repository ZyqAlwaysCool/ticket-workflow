'''
Description: 
Author: zyq
Date: 2026-02-10 11:09:40
LastEditors: zyq
LastEditTime: 2026-02-28 09:40:00
'''


from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from arq.connections import RedisSettings, create_pool
from arq.constants import job_key_prefix
from arq.jobs import deserialize_job

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _to_iso_time(ms_timestamp: float | None) -> str | None:
    if ms_timestamp is None:
        return None
    return datetime.fromtimestamp(ms_timestamp / 1000).isoformat()


async def _fetch_jobs(queue_name: str, limit: int) -> list[dict[str, Any]]:
    from core.config.config_center import get_app_config

    app_config = get_app_config()
    pool = await create_pool(
        RedisSettings(
            host=app_config.redis_host,
            port=app_config.redis_port,
            database=app_config.redis_db,
            password=app_config.redis_password,
        )
    )
    try:
        end_index = limit - 1 if limit > 0 else -1
        job_ids = await pool.zrange(queue_name, 0, end_index)
        results: list[dict[str, Any]] = []

        for job_id_bytes in job_ids:
            job_id = job_id_bytes.decode()
            score = await pool.zscore(queue_name, job_id)
            raw = await pool.get(job_key_prefix + job_id)

            job_info: dict[str, Any] = {
                "job_id": job_id,
                "queue_name": queue_name,
                "score": score,
                "scheduled_time": _to_iso_time(score),
                "payload_exists": raw is not None,
            }

            if raw:
                job_def = deserialize_job(raw)
                job_info.update(
                    {
                        "function": job_def.function,
                        "args": job_def.args,
                        "kwargs": job_def.kwargs,
                        "job_try": job_def.job_try,
                        "enqueue_time": job_def.enqueue_time.isoformat(),
                    }
                )

            results.append(job_info)

        return results
    finally:
        await pool.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect ARQ queue jobs")
    parser.add_argument("--queue", default="", help="Queue name override")
    parser.add_argument("--limit", type=int, default=50, help="Max jobs to show")
    args = parser.parse_args()

    from core.config.config_center import get_worker_config

    queue_name = args.queue or get_worker_config().queue_name
    results = asyncio.run(_fetch_jobs(queue_name, args.limit))
    print(
        json.dumps(
            results,
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )


if __name__ == "__main__":
    main()
