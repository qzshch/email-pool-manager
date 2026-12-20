# -*- coding: utf-8 -*-
"""邮箱池服务：批量注册、托管、探活、自动补池、注册联动捕获、定时调度。

- mail.tm 探活 = 重登（兼做保活，新 token 回写池表）
- tempmail.lol 邮箱天然短时效，探活判死属预期
- 批量创建串行执行（mail.tm 建号节流 ~6s/个，退避内置在 mailtm.py）
"""
import asyncio
import random
import string
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func

from .config import get_config
from .database import EmailPoolItem, db
from .email_utils.corekiln import corekiln_list_messages, corekiln_register_address
from .email_utils.mailtm import (
    MAILTM_DEFAULT_BASE_URL,
    create_mailtm_account,
    mailtm_delete_account,
)
from .email_utils.pool_health import check_imap_alive, check_mailtm_alive, check_tempmail_alive
from .email_utils.tempmail import create_tempmail_inbox
from .email_hub import hub
from .log_manager import log_manager as log

TEMPMAIL_DEFAULT_BASE_URL = "https://api.tempmail.lol/v2"
VALID_PROVIDERS = ("mail_tm", "tempmail_lol", "imap", "corekiln")
MAX_BATCH_CREATE = 50
MAX_REPLENISH_PER_CYCLE = 10

_task_state = {"running": False, "kind": "", "done": 0, "total": 0, "success": 0, "fail": 0, "unverified": 0}
_scheduler_task: Optional[asyncio.Task] = None
# 全局建号串行锁：mail.tm 创建接口有节流，平台任务与池任务不能并发建号
_create_lock = asyncio.Lock()


def _parse_iso_utc(value) -> Optional[datetime]:
    """Worker 返回的 ISO 8601（带 Z）→ UTC naive datetime。"""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except Exception:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def get_task_status() -> dict:
    return dict(_task_state)


def _push_task() -> None:
    """把当前任务进度推给已连接的面板（WebSocket）。"""
    hub.push({"type": "task", "task": dict(_task_state)})


def provider_counts() -> dict[str, int]:
    """各 provider 在邮箱池中的数量（平台列表/侧栏数量展示用）。"""
    with db.get_session() as session:
        rows = (
            session.query(EmailPoolItem.provider, func.count(EmailPoolItem.id))
            .group_by(EmailPoolItem.provider)
            .all()
        )
    return {str(provider): int(count) for provider, count in rows}


def _norm_domain(value: object) -> str:
    return str(value or "").strip().lower().lstrip("@")


def corekiln_domain_entries(cfg: dict) -> list[dict]:
    """自有域名列表：每项 {domain, base_url, api_token}；base_url/api_token 留空继承全局 corekiln_*。

    兼容旧配置：corekiln_domains 为空时回退 corekiln_domain（corekiln.com）。
    """
    default_base = str(cfg.get("corekiln_base_url") or "").strip()
    default_token = str(cfg.get("corekiln_api_token") or "").strip()
    entries: list[dict] = []
    seen: set[str] = set()
    raw = cfg.get("corekiln_domains")
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            domain = _norm_domain(item.get("domain"))
            if not domain or domain in seen:
                continue
            seen.add(domain)
            entries.append({
                "domain": domain,
                "base_url": str(item.get("base_url") or "").strip() or default_base,
                "api_token": str(item.get("api_token") or "").strip() or default_token,
            })
    if not entries:
        legacy = _norm_domain(cfg.get("corekiln_domain") or "corekiln.com")
        if legacy:
            entries.append({"domain": legacy, "base_url": default_base, "api_token": default_token})
    return entries


def corekiln_entry_for_domain(cfg: dict, domain: str) -> Optional[dict]:
    domain = _norm_domain(domain)
    if not domain:
        return None
    for entry in corekiln_domain_entries(cfg):
        if entry["domain"] == domain:
            return entry
    return None


def corekiln_entry_for_address(cfg: dict, address: str) -> dict:
    """按邮箱地址域名匹配自有域名配置；找不到时回退第一个域名/全局配置。"""
    domain = address.rsplit("@", 1)[-1] if "@" in address else ""
    entry = corekiln_entry_for_domain(cfg, domain)
    if entry:
        return entry
    entries = corekiln_domain_entries(cfg)
    if entries:
        return entries[0]
    return {
        "domain": _norm_domain(domain),
        "base_url": str(cfg.get("corekiln_base_url") or "").strip(),
        "api_token": str(cfg.get("corekiln_api_token") or "").strip(),
    }


def _insert_item(
    provider: str,
    address: str,
    token: str = "",
    password: str = "",
    account_id: str = "",
    purpose: str = "",
    status: str = "active",
    detail: str = "",
    imap_host: str = "",
    imap_port: int = 993,
) -> bool:
    with db.get_session() as session:
        exists = (
            session.query(EmailPoolItem)
            .filter(EmailPoolItem.provider == provider, EmailPoolItem.address == address)
            .first()
        )
        if exists:
            return False
        session.add(
            EmailPoolItem(
                provider=provider,
                address=address,
                token=token or "",
                password=password or "",
                mailtm_account_id=account_id or "",
                purpose=purpose or "",
                status=status,
                status_detail=detail,
                imap_host=imap_host or "",
                imap_port=imap_port or 993,
            )
        )
    return True


def capture_email(provider: str, address: str, token: str, password: str = "", account_id: str = "") -> bool:
    """注册流程创建的临时邮箱自动入池（幂等，绝不抛错打断注册）。"""
    try:
        cfg = get_config()
        if not cfg.get("email_pool_auto_capture", True):
            return False
        if provider not in ("mail_tm", "tempmail_lol") or not address:
            return False
        ok = _insert_item(
            provider, address, token=token or "", password=password or "",
            account_id=account_id or "", detail="注册流程自动捕获",
        )
        if ok:
            log.info(f"[EMAILPOOL] 已自动入池: {address}")
        return ok
    except Exception as e:
        log.warning(f"[EMAILPOOL] 自动入池失败 {address}: {e}")
        return False


async def create_one(provider: str, purpose: str = "", detail: str = "手动创建", domain: str = "") -> dict:
    """创建单个邮箱并入池（全局串行，遵守 mail.tm 建号节流）。

    返回 {"ok": bool, "address": str|None, "message": str}。
    平台引擎（mail_tm / tempmail_lol）与池批量创建都走这里。
    """
    cfg = get_config()
    if provider == "mail_tm":
        async with _create_lock:
            address, password, token, account_id = await create_mailtm_account(
                cfg.get("mailtm_base_url", MAILTM_DEFAULT_BASE_URL)
            )
        if not (address and token):
            return {"ok": False, "address": None, "message": "mail.tm 创建失败"}
        _insert_item("mail_tm", address, token=token, password=password or "",
                     account_id=account_id or "", purpose=purpose, detail=detail)
        return {"ok": True, "address": address, "message": "ok"}
    if provider == "tempmail_lol":
        async with _create_lock:
            address, token = await create_tempmail_inbox(
                cfg.get("tempmail_base_url", TEMPMAIL_DEFAULT_BASE_URL)
            )
        if not (address and token):
            return {"ok": False, "address": None, "message": "tempmail.lol 创建失败"}
        _insert_item("tempmail_lol", address, token=token, purpose=purpose, detail=detail)
        return {"ok": True, "address": address, "message": "ok"}
    if provider == "corekiln":
        # 自有域名 catch-all：地址无需远端创建，Worker 仅登记；未登记也能收信
        domain = _norm_domain(domain)
        entries = corekiln_domain_entries(cfg)
        if domain:
            entry = corekiln_entry_for_domain(cfg, domain)
            if not entry:
                return {"ok": False, "address": None, "message": f"域名 {domain} 未配置，请先在「自有域名」中添加"}
        elif entries:
            entry = entries[0]
        else:
            return {"ok": False, "address": None, "message": "未配置自有域名"}
        base_url, api_token = entry["base_url"], entry["api_token"]
        if not (base_url and api_token):
            return {"ok": False, "address": None, "message": f"域名 {entry['domain']} 未配置 Worker API/token"}
        local = "".join(random.choices(string.ascii_lowercase, k=12)) + str(random.randint(100, 999))
        address = f"{local}@{entry['domain']}"
        registered, reg_detail = await corekiln_register_address(base_url, api_token, address)
        _insert_item(
            "corekiln", address, purpose=purpose,
            detail=f"{entry['domain']} · {reg_detail}",
        )
        return {"ok": True, "address": address, "message": "ok" if registered else f"登记失败({reg_detail})，catch-all 仍可收信"}
    return {"ok": False, "address": None, "message": f"不支持的 provider: {provider}"}


async def batch_create(provider: str, count: int, purpose: str = "", domain: str = "") -> dict:
    if provider not in ("mail_tm", "tempmail_lol", "corekiln"):
        return {"ok": False, "message": "provider 仅支持 mail_tm / tempmail_lol / corekiln（IMAP 邮箱请用手动导入）"}
    domain = _norm_domain(domain)
    if provider == "corekiln" and domain and not corekiln_entry_for_domain(get_config(), domain):
        return {"ok": False, "message": f"域名 {domain} 未配置，请先在「自有域名」中添加"}
    count = max(1, min(int(count or 0), MAX_BATCH_CREATE))
    if _task_state["running"]:
        return {"ok": False, "message": "已有池任务在执行，请稍后再试"}
    _task_state.update(running=True, kind="batch_create", done=0, total=count, success=0, fail=0)
    _push_task()
    log.info(f"[EMAILPOOL] 批量创建开始: provider={provider} count={count}" + (f" domain={domain}" if domain else ""))
    try:
        for i in range(count):
            result = await create_one(provider, purpose=purpose, detail="池批量创建", domain=domain)
            if result["ok"]:
                _task_state["success"] += 1
                log.success(f"[EMAILPOOL] 进度 {i + 1}/{count}: {result['address']}")
            else:
                _task_state["fail"] += 1
            _task_state["done"] += 1
            _push_task()
    finally:
        _task_state["running"] = False
        _push_task()
        hub.push({"type": "refresh"})
        log.info(f"[EMAILPOOL] 批量创建结束: 成功 {_task_state['success']}, 失败 {_task_state['fail']}")
    return {"ok": True, "message": f"批量创建完成: 成功 {_task_state['success']}, 失败 {_task_state['fail']}"}


async def _check_item(provider: str, address: str, password: str, token: str,
                      imap_host: str, imap_port: int, cfg: dict) -> tuple[bool, str, Optional[str], Optional[datetime], bool]:
    """返回 (alive, detail, new_token, last_message_at, transport_error)。

    transport_error=True 表示本次探活因网络/服务异常未拿到有效结论，调用方不得判死。
    """
    if provider == "mail_tm":
        ok, detail, new_token = await check_mailtm_alive(
            cfg.get("mailtm_base_url", MAILTM_DEFAULT_BASE_URL), address, password
        )
        return ok, detail, new_token, None, detail.startswith("网络异常")
    if provider == "tempmail_lol":
        ok, detail, new_token = await check_tempmail_alive(
            cfg.get("tempmail_base_url", TEMPMAIL_DEFAULT_BASE_URL), token
        )
        return ok, detail, new_token, None, detail.startswith("异常:")
    if provider == "imap":
        ok, detail, new_token = check_imap_alive(imap_host, imap_port or 993, address, password)
        return ok, detail, new_token, None, False
    if provider == "corekiln":
        entry = corekiln_entry_for_address(cfg, address)
        base_url, api_token = entry["base_url"], entry["api_token"]
        ok, items, detail = await corekiln_list_messages(base_url, api_token, address, limit=1)
        if not ok and detail.startswith("异常:"):
            # 网络/代理瞬断：稍等重试一次
            await asyncio.sleep(1.0)
            ok, items, detail = await corekiln_list_messages(base_url, api_token, address, limit=1)
        if ok:
            last_at = _parse_iso_utc(items[0].get("received_at")) if items else None
            return True, "worker API 可达", None, last_at, False
        # Worker/API 不可用（网络异常 / token 无效 / HTTP 错误）无法断言邮箱死活：不判死，等下次复检
        return False, f"未判死: worker 不可达: {detail}", None, None, True
    return False, f"未知 provider: {provider}", None, None, False


def _update_check_result(item_id: int, alive: bool, detail: str, new_token: Optional[str],
                         last_message_at: Optional[datetime] = None,
                         touch_last_message: bool = False,
                         transport_error: bool = False) -> None:
    with db.get_session() as session:
        item = session.get(EmailPoolItem, item_id)
        if not item:
            return
        item.status_detail = (detail or "")[:250]
        if transport_error and not alive:
            # 本次未获得有效结论：保留原状态；不更新 last_checked_at（下次全量/到期复检仍会重试）
            if new_token:
                item.token = new_token
            return
        item.status = "active" if alive else "dead"
        item.last_checked_at = datetime.utcnow()
        if touch_last_message:
            item.last_message_at = last_message_at
        if new_token:
            item.token = new_token


async def check_single(item_id: int) -> dict:
    cfg = get_config()
    with db.get_session() as session:
        item = session.get(EmailPoolItem, item_id)
        if not item:
            return {"ok": False, "message": "邮箱不存在"}
        provider, address = item.provider, item.address
        password, token = item.password or "", item.token or ""
        imap_host, imap_port = item.imap_host or "", item.imap_port or 993
    alive, detail, new_token, last_at, transport_error = await _check_item(
        provider, address, password, token, imap_host, imap_port, cfg
    )
    _update_check_result(item_id, alive, detail, new_token, last_at,
                         touch_last_message=(alive and provider == "corekiln"),
                         transport_error=transport_error)
    verdict = "存活" if alive else ("未判死（传输异常）" if transport_error else "死亡")
    log.info(f"[EMAILPOOL] 单条探活 {address}: {verdict} ({detail})")
    hub.push({"type": "refresh"})
    return {"ok": True, "id": item_id, "alive": alive, "detail": detail, "unverified": transport_error}


async def check_all() -> dict:
    if _task_state["running"]:
        return {"ok": False, "message": "已有池任务在执行，请稍后再试"}
    cfg = get_config()
    dead_days = max(0, int(cfg.get("email_pool_dead_recheck_days", 7) or 0))
    cutoff = datetime.utcnow() - timedelta(days=dead_days) if dead_days > 0 else None
    with db.get_session() as session:
        # 每次全量探活：active/unknown 全查；dead 低频复检（超过 dead_days 天的才重查，0=不复检）
        items = session.query(EmailPoolItem).all()
        targets = []
        dead_due = 0
        dead_skipped = 0
        for i in items:
            if i.status == "dead":
                if dead_days <= 0 or (i.last_checked_at and i.last_checked_at > cutoff):
                    dead_skipped += 1
                    continue
                dead_due += 1
            targets.append(
                (i.id, i.provider, i.address, i.password or "", i.token or "", i.imap_host or "", i.imap_port or 993)
            )
    total = len(targets)
    _task_state.update(running=True, kind="check_all", done=0, total=total, success=0, fail=0, unverified=0)
    _push_task()
    log.info(
        f"[EMAILPOOL] 全量探活开始: {total} 条"
        f"（含到期 dead 复检 {dead_due} 条，跳过未到期 dead {dead_skipped} 条，dead 复检周期 {dead_days} 天）"
    )
    try:
        for item_id, provider, address, password, token, imap_host, imap_port in targets:
            alive, detail, new_token, last_at, transport_error = await _check_item(
                provider, address, password, token, imap_host, imap_port, cfg
            )
            _update_check_result(item_id, alive, detail, new_token, last_at,
                                 touch_last_message=(alive and provider == "corekiln"),
                                 transport_error=transport_error)
            _task_state["done"] += 1
            if transport_error:
                _task_state["unverified"] += 1
                log.warning(f"[EMAILPOOL] 探活未判死（保留原状态）: {address} ({detail})")
            else:
                _task_state["success" if alive else "fail"] += 1
            _push_task()
        target = int(cfg.get("email_pool_target_size", 0) or 0)
        if target > 0:
            await _replenish_mailtm(cfg, target)
    finally:
        _task_state["running"] = False
        _push_task()
        hub.push({"type": "refresh"})
        log.info(
            f"[EMAILPOOL] 全量探活结束: 存活 {_task_state['success']}, 死亡 {_task_state['fail']}, "
            f"未判死 {_task_state['unverified']}"
        )
    return {
        "ok": True,
        "message": (
            f"探活完成: 存活 {_task_state['success']}, 死亡 {_task_state['fail']}, "
            f"未判死 {_task_state['unverified']}"
        ),
    }


async def _replenish_mailtm(cfg: dict, target: int) -> None:
    with db.get_session() as session:
        alive_count = (
            session.query(EmailPoolItem)
            .filter(EmailPoolItem.provider == "mail_tm", EmailPoolItem.status == "active")
            .count()
        )
    deficit = min(target - alive_count, MAX_REPLENISH_PER_CYCLE)
    if deficit <= 0:
        return
    log.info(f"[EMAILPOOL] 自动补池: mail.tm 存活 {alive_count}/{target}，本轮补建 {deficit}")
    for _ in range(deficit):
        result = await create_one("mail_tm", detail="自动补池")
        if not result["ok"]:
            log.warning("[EMAILPOOL] 自动补池中断: 创建失败")
            break
        log.success(f"[EMAILPOOL] 补池成功: {result['address']}")


async def delete_item(item_id: int, purge_remote: bool = False) -> dict:
    with db.get_session() as session:
        item = session.get(EmailPoolItem, item_id)
        if not item:
            return {"ok": False, "message": "邮箱不存在"}
        provider, address = item.provider, item.address
        account_id, token = item.mailtm_account_id or "", item.token or ""
        session.delete(item)
    detail = "本地已移除"
    if purge_remote and provider == "mail_tm":
        cfg = get_config()
        ok, remote_detail = await mailtm_delete_account(
            cfg.get("mailtm_base_url", MAILTM_DEFAULT_BASE_URL), account_id, token
        )
        detail = f"本地已移除；远端删除{'成功' if ok else '失败: ' + remote_detail}"
    log.info(f"[EMAILPOOL] 删除 {address}: {detail}")
    return {"ok": True, "message": detail}


async def get_messages(item_id: int, limit: int = 20) -> dict:
    """读取某个池内邮箱的最新邮件（目前仅 corekiln 支持在线读信）。"""
    cfg = get_config()
    with db.get_session() as session:
        item = session.get(EmailPoolItem, item_id)
        if not item:
            return {"ok": False, "items": [], "message": "邮箱不存在"}
        if item.provider != "corekiln":
            return {"ok": False, "items": [], "message": "仅 corekiln 邮箱支持在线查看邮件"}
        address = item.address
    entry = corekiln_entry_for_address(cfg, address)
    ok, items, detail = await corekiln_list_messages(
        entry["base_url"], entry["api_token"], address, limit=limit
    )
    return {"ok": ok, "items": items or [], "message": detail}


def _get_interval_hours() -> int:
    try:
        return int(get_config().get("email_pool_check_interval_hours", 24) or 0)
    except Exception:
        return 24


async def _pool_scheduler_loop() -> None:
    while True:
        try:
            interval_hours = _get_interval_hours()
            if interval_hours <= 0:
                await asyncio.sleep(600)  # 关闭状态下每 10 分钟重读一次配置
                continue
            await check_all()
            interval_hours = _get_interval_hours()  # 探活期间配置可能被修改
            await asyncio.sleep(max(interval_hours, 1) * 3600 if interval_hours > 0 else 600)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("[EMAILPOOL] 定时探活异常", e)
            await asyncio.sleep(300)


def start_pool_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_task = asyncio.create_task(_pool_scheduler_loop())
        log.info("[EMAILPOOL] 定时探活调度器已启动")


def stop_pool_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task and not _scheduler_task.done():
        _scheduler_task.cancel()
    _scheduler_task = None
    log.info("[EMAILPOOL] 定时探活调度器已停止")
