"""
Description:
Author: zyq
Date: 2026-02-09 17:49:50
LastEditors: zyq
LastEditTime: 2026-02-28 09:31:51
"""

from fastapi import APIRouter

from agents.travel.router import travel_router

api_router = APIRouter()
api_router.include_router(travel_router)
