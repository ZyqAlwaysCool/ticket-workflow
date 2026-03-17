'''
Description: mongodb存储
Author: zyq
Date: 2026-02-09 10:03:36
LastEditors: zyq
LastEditTime: 2026-02-28 09:36:31
'''


import asyncio
import os
from pathlib import Path
from typing import List, Tuple

from bson import ObjectId
from gridfs.errors import NoFile
from loguru import logger
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorGridFSBucket

from core.config.config_center import get_app_config


class MongoStorage:
    def __init__(
        self,
        db_name: str = "mongo_storage_default_database",
        collection_name: str = "mongo_storage_default_collection",
    ):
        app_config = get_app_config()
        mg_host = (
            os.getenv("TICKET_WORKFLOW_MONGO_HOST")
            or app_config.TICKET_WORKFLOW_MONGO_HOST
        )
        mg_port = (
            os.getenv("TICKET_WORKFLOW_MONGO_PORT")
            or app_config.TICKET_WORKFLOW_MONGO_PORT
        )

        self.client = AsyncIOMotorClient(host=mg_host, port=int(mg_port))
        self.db = self.client[db_name]
        self.col = self.db[collection_name]
        self.fs = AsyncIOMotorGridFSBucket(self.db)

        logger.info(f"MongoStorage init done. db=({self.db}) collection=({self.col})")

    async def upload_to_gridfs(
        self, file_path: str | Path, filename: str | None = None
    ) -> str:
        """Upload file to GridFS."""
        file_path = Path(file_path)
        filename = filename or file_path.name
        file_data = await asyncio.to_thread(file_path.read_bytes)
        file_id = await self.fs.upload_from_stream(filename, file_data)
        return str(file_id)

    async def download_from_gridfs(self, filename: str, save_path: str | Path) -> bool:
        """Download file by filename."""
        save_path = Path(save_path)
        try:
            grid_out = await self.fs.open_download_stream_by_name(filename)
        except NoFile:
            logger.error(f"'{filename}' not found in GridFS")
            return False

        file_data = await grid_out.read()
        await asyncio.to_thread(save_path.write_bytes, file_data)
        return True

    async def download_from_gridfs_by_fid(
        self, file_id: str, save_path: str | Path
    ) -> None:
        file_object_id = ObjectId(file_id) if isinstance(file_id, str) else file_id
        grid_out = await self.fs.open_download_stream(file_object_id)
        file_data = await grid_out.read()
        await asyncio.to_thread(Path(save_path).write_bytes, file_data)

    async def get_file_content_from_gridfs(self, file_id: str) -> bytes | None:
        """Get file content from GridFS by file id."""
        try:
            file_object_id = ObjectId(file_id) if isinstance(file_id, str) else file_id
            grid_out = await self.fs.open_download_stream(file_object_id)
            return await grid_out.read()
        except NoFile:
            logger.error(f"File not found in GridFS: {file_id}")
            return None
        except Exception as e:
            logger.error(f"Failed to get file from GridFS: {file_id}, error: {str(e)}")
            return None

    async def delete_from_gridfs(self, filename: str) -> bool:
        """Delete file by filename (first matched)."""
        cursor = self.fs.find({"filename": filename})
        file_doc = None
        async for doc in cursor:
            file_doc = doc
            break

        if not file_doc:
            return False

        await self.fs.delete(file_doc._id)
        return True

    async def list_files_from_gridfs(self) -> List[str]:
        """List all filenames in GridFS (unique)."""
        names = set()
        async for doc in self.fs.find({}):
            names.add(doc.filename)
        return list(names)

    async def create_record(self, data: dict) -> None:
        logger.info(f"create record. data=({data})")
        await self.col.insert_one(data)
        logger.info("create record success.")

    async def delete_record(self, data: dict) -> None:
        logger.info(f"delete record. data=({data})")
        await self.col.delete_one(data)
        logger.info("delete record success.")

    async def find_record(
        self, filter: dict, sort: List[Tuple] = None, limit: int = None
    ) -> List[dict]:
        logger.info(f"find record. filter=({filter}) sort=({sort}) limit=({limit})")
        cursor = self.col.find(filter)

        if sort:
            cursor = cursor.sort(sort)
        if limit:
            cursor = cursor.limit(limit)

        record_list: List[dict] = []
        async for doc in cursor:
            record_list.append(doc)
            if limit and len(record_list) >= limit:
                break

        logger.info(f"find record success. count={len(record_list)}")
        return record_list

    async def update_record(self, filter: dict, data: dict) -> bool:
        logger.info(f"update record. filter=({filter}) data=({data})")
        result = await self.col.update_one(filter, {"$set": data})
        logger.info(
            f"update record success. matched: {result.matched_count}, modified: {result.modified_count}"
        )
        return result.modified_count > 0

    async def update_many(self, filter: dict, data: dict) -> int:
        """Batch update records."""
        logger.info(f"update many records. filter=({filter}) data=({data})")
        result = await self.col.update_many(filter, {"$set": data})
        logger.info(
            f"update many records success. matched: {result.matched_count}, modified: {result.modified_count}"
        )
        return result.modified_count

    def close_client(self) -> None:
        logger.info("close mongo client.")
        self.client.close()
