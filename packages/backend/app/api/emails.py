from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import email_pool
from ..database import EmailPoolItem, db
from ..email_hub import hub

router = APIRouter(prefix="/api/emails", tags=["emails"])


class EmailImport(BaseModel):
    provider: str  # mail_tm | tempmail_lol | imap
    address: str
    password: str = ""
    token: str = ""
    imap_host: str = ""
    imap_port: int = 993
    purpose: str = ""


class BatchCreateRequest(BaseModel):
    provider: str
    count: int = 1
    purpose: str = ""
    domain: str = ""


class CheckRequest(BaseModel):
    id: int


class EmailUpdate(BaseModel):
    purpose: Optional[str] = None
    pinned: Optional[bool] = None


@router.get("")
async def list_emails(
    provider: str = "",
    status: str = "",
    search: str = "",
    domain: str = "",
    pinned: bool = False,
    page: int = 1,
    page_size: int = 50,
    include_secret: bool = False,
):
    with db.get_session() as session:
        query = session.query(EmailPoolItem)
        if provider:
            query = query.filter(EmailPoolItem.provider == provider)
        if status:
            query = query.filter(EmailPoolItem.status == status)
        if search:
            query = query.filter(EmailPoolItem.address.ilike(f"%{search}%"))
        if domain:
            d = domain.strip().lower().lstrip("@")
            if d:
                query = query.filter(EmailPoolItem.address.ilike(f"%@{d}"))
        if pinned:
            query = query.filter(EmailPoolItem.pinned.is_(True))
        total = query.count()
        items = (
            query.order_by(EmailPoolItem.pinned.desc(), EmailPoolItem.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        return {
            "items": [i.to_dict(include_secret) for i in items],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


@router.post("")
async def import_email(data: EmailImport):
    if data.provider not in email_pool.VALID_PROVIDERS:
        raise HTTPException(status_code=400, detail="provider 仅支持 mail_tm / tempmail_lol / imap / corekiln")
    address = data.address.strip()
    if not address or "@" not in address:
        raise HTTPException(status_code=400, detail="地址无效")
    if data.provider == "imap" and not data.imap_host.strip():
        raise HTTPException(status_code=400, detail="IMAP 导入需提供 imap_host")
    with db.get_session() as session:
        exists = (
            session.query(EmailPoolItem)
            .filter(EmailPoolItem.provider == data.provider, EmailPoolItem.address == address)
            .first()
        )
        if exists:
            raise HTTPException(status_code=400, detail="该邮箱已在池中")
        item = EmailPoolItem(
            provider=data.provider,
            address=address,
            password=data.password,
            token=data.token,
            imap_host=data.imap_host,
            imap_port=data.imap_port,
            purpose=data.purpose,
            status="unknown",
            status_detail="手动导入待探活",
        )
        session.add(item)
        session.flush()
        item_id = item.id
    hub.push({"type": "refresh"})
    return {"ok": True, "id": item_id, "message": "已导入，建议立即探活"}


@router.post("/batch-create")
async def batch_create(req: BatchCreateRequest):
    result = await email_pool.batch_create(req.provider, req.count, req.purpose, req.domain)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message", "创建失败"))
    return result


@router.get("/task-status")
async def task_status():
    return email_pool.get_task_status()


@router.post("/check")
async def check_one(req: CheckRequest):
    return await email_pool.check_single(req.id)


@router.post("/check-all")
async def check_all():
    result = await email_pool.check_all()
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message", "探活失败"))
    return result


@router.put("/{item_id}")
async def update_email(item_id: int, data: EmailUpdate):
    with db.get_session() as session:
        item = session.get(EmailPoolItem, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="邮箱不存在")
        if data.purpose is not None:
            item.purpose = data.purpose
        if data.pinned is not None:
            item.pinned = bool(data.pinned)
    hub.push({"type": "refresh"})
    return {"ok": True, "message": "已更新"}


@router.delete("/{item_id}")
async def delete_email(item_id: int, purge_remote: bool = False):
    result = await email_pool.delete_item(item_id, purge_remote)
    hub.push({"type": "refresh"})
    return result


@router.get("/{item_id}/messages")
async def email_messages(item_id: int, limit: int = 20):
    """读取池内邮箱的最新邮件（corekiln 自有域名邮箱支持）。"""
    return await email_pool.get_messages(item_id, limit=limit)


@router.get("/stats/summary")
async def stats_summary():
    with db.get_session() as session:
        base = session.query(EmailPoolItem)
        total = base.count()
        active = (
            session.query(EmailPoolItem).filter(EmailPoolItem.status == "active").count()
        )
        dead = session.query(EmailPoolItem).filter(EmailPoolItem.status == "dead").count()
        unknown = (
            session.query(EmailPoolItem).filter(EmailPoolItem.status == "unknown").count()
        )
        by_provider = {
            provider: session.query(EmailPoolItem).filter(EmailPoolItem.provider == provider).count()
            for provider in email_pool.VALID_PROVIDERS
        }
        corekiln_addresses = [
            addr for (addr,) in session.query(EmailPoolItem.address)
            .filter(EmailPoolItem.provider == "corekiln")
            .all()
        ]
    by_domain: dict[str, int] = {}
    for addr in corekiln_addresses:
        d = str(addr or "").rsplit("@", 1)[-1].lower()
        if d:
            by_domain[d] = by_domain.get(d, 0) + 1
    return {
        "total": total,
        "active": active,
        "dead": dead,
        "unknown": unknown,
        "by_provider": by_provider,
        "by_domain": by_domain,
    }
