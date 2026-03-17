'''
Description: 屏蔽敏感信息
Author: zyq
Date: 2026-02-24 16:51:39
LastEditors: zyq
LastEditTime: 2026-02-25 09:21:42
'''

from __future__ import annotations

from typing import Dict


def _mask_secret(value: str) -> str:
    if not value:
        return value
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}****{value[-4:]}"


def mask_authorization(value: str) -> str:
    if not value:
        return value
    parts = value.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return f"{parts[0]} {_mask_secret(parts[1])}"
    return _mask_secret(value)


def mask_sensitive_headers(headers: Dict[str, str] | None) -> Dict[str, str] | None:
    if not headers:
        return headers
    masked = dict(headers)
    for key, value in masked.items():
        if key.lower() == "authorization":
            masked[key] = mask_authorization(value)
    return masked
