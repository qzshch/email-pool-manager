from fastapi import APIRouter

from .. import email_pool
from ..platforms.registry import registry

router = APIRouter(prefix="/api/platforms", tags=["platforms"])


def list_platforms_payload() -> list[dict]:
    """平台列表 + 邮箱池内数量（pool_count，仅邮箱类平台）。"""
    items = registry.list_platforms()
    counts = email_pool.provider_counts()
    for item in items:
        if item["id"] in email_pool.VALID_PROVIDERS:
            item["pool_count"] = counts.get(item["id"], 0)
    return items


@router.get("")
async def list_platforms():
    return list_platforms_payload()


@router.get("/{platform_id}")
async def get_platform(platform_id: str):
    eng = registry.get(platform_id)
    if not eng:
        return {"error": "平台不存在"}
    return eng.get_status()


@router.get("/{platform_id}/config-fields")
async def get_config_fields(platform_id: str):
    eng = registry.get(platform_id)
    if not eng:
        return {"error": "平台不存在"}
    return eng.get_config_fields()
