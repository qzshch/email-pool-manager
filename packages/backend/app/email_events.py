# -*- coding: utf-8 -*-
"""邮箱池实时事件桥（Cloudflare Worker → 后端）。

链路：外部邮件 → CF Email Routing → Worker 收信存 D1 → Worker 通知 Durable Object
→ 本模块通过 WebSocket 长连接（后端主动连 Worker，无需公网暴露后端）收到事件
→ 更新 DB last_message_at → 通过 /api/ws/emails 推送给前端。

说明：Worker/D1 不会主动连接内网后端，因此后端与 Worker 之间有且仅有一条常驻
WebSocket 连接（断线指数退避重连；重连后补查一次最新邮件）。无轮询。
"""
import asyncio
import json
from datetime import datetime, timezone
from typing import Optional

from websockets.asyncio.client import connect as ws_connect

from .config import get_config
from .database import EmailPoolItem, db
from .email_hub import hub
from .email_utils.corekiln import corekiln_list_messages
from .log_manager import log_manager as log


def _parse_iso_utc(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except Exception:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() + "Z" if dt else None


def _apply_mail_received(
    address: str, received_at: Optional[datetime], subject: str = "", sender: str = ""
) -> Optional[dict]:
    """写入 last_message_at（并恢复 active 状态）；返回给前端的 mail 事件，无变化返回 None。"""
    if not address or not received_at:
        return None
    with db.get_session() as session:
        item = (
            session.query(EmailPoolItem)
            .filter(EmailPoolItem.provider == "corekiln", EmailPoolItem.address == address)
            .first()
        )
        if not item:
            return None
        changed = item.last_message_at is None or received_at > item.last_message_at
        if changed:
            item.last_message_at = received_at
        if item.status != "active":
            item.status = "active"
            item.status_detail = "收到新邮件"
            changed = True
    if not changed:
        return None
    return {
        "type": "mail",
        "address": address,
        "last_message_at": _iso_utc(received_at),
        "status": "active",
        "subject": subject,
        "sender": sender,
    }


async def _handle_event(raw: str | bytes) -> None:
    try:
        data = json.loads(raw)
    except Exception:
        return
    if not isinstance(data, dict) or data.get("type") != "mail":
        return
    dt = _parse_iso_utc(data.get("received_at"))
    event = _apply_mail_received(
        str(data.get("address") or ""), dt, str(data.get("subject") or ""), str(data.get("sender") or "")
    )
    if event:
        log.info(f"[EMAILPOOL] 实时事件: 新邮件 {event['address']} ({data.get('received_at')})")
        await hub.broadcast(event)


async def _catch_up(base_url: str, token: str) -> None:
    """连接建立/重连后补查一次（仅一次，不做周期轮询），防止断线期间漏事件。"""
    ok, items, _detail = await corekiln_list_messages(base_url, token, "", limit=100)
    if not ok:
        return
    latest: dict[str, tuple[datetime, dict]] = {}
    for m in items or []:
        addr = str(m.get("address") or "")
        dt = _parse_iso_utc(m.get("received_at"))
        if not addr or not dt:
            continue
        cur = latest.get(addr)
        if cur is None or dt > cur[0]:
            latest[addr] = (dt, m)
    events = []
    for addr, (dt, m) in latest.items():
        ev = _apply_mail_received(addr, dt, str(m.get("subject") or ""), str(m.get("sender") or ""))
        if ev:
            events.append(ev)
    for ev in events:
        await hub.broadcast(ev)
    if events:
        log.info(f"[EMAILPOOL] 实时事件补查: 更新 {len(events)} 个邮箱最后邮件时间")


class _CloudflareEventClient:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url
        self.token = token
        self.task: Optional[asyncio.Task] = None

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()

    async def _run(self) -> None:
        backoff = 2
        while True:
            try:
                await _catch_up(self.base_url, self.token)
                uri = (
                    self.base_url.rstrip("/")
                    .replace("https://", "wss://")
                    .replace("http://", "ws://")
                    + "/v1/events"
                )
                async with ws_connect(
                    uri,
                    additional_headers={"Authorization": f"Bearer {self.token}"},
                    open_timeout=15,
                    ping_interval=30,
                    ping_timeout=30,
                    max_size=2**20,
                ) as ws:
                    log.info(f"[EMAILPOOL] 实时事件通道已连接: {uri}")
                    backoff = 2
                    async for raw in ws:
                        await _handle_event(raw)
                log.warning("[EMAILPOOL] 实时事件通道已关闭，将重连")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning(
                    f"[EMAILPOOL] 实时事件通道异常（{type(e).__name__}: {e}），{backoff}s 后重连"
                )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)


_clients: dict[str, _CloudflareEventClient] = {}
_supervisor_task: Optional[asyncio.Task] = None


def _clients_to_run(cfg: dict) -> dict[str, tuple[str, str]]:
    from .email_pool import corekiln_domain_entries

    want: dict[str, tuple[str, str]] = {}
    for entry in corekiln_domain_entries(cfg):
        base = str(entry.get("base_url") or "")
        tok = str(entry.get("api_token") or "")
        if base and tok:
            want[base.rstrip("/")] = (base, tok)
    return want


async def _sync_clients() -> None:
    want = _clients_to_run(get_config())
    for key in list(_clients):
        if key not in want:
            await _clients.pop(key).stop()
    for key, (base, tok) in want.items():
        cur = _clients.get(key)
        if cur is None or cur.token != tok:
            if cur is not None:
                await cur.stop()
            cli = _CloudflareEventClient(base, tok)
            cli.start()
            _clients[key] = cli


async def _supervisor() -> None:
    while True:
        try:
            await _sync_clients()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning(f"[EMAILPOOL] 实时事件配置同步异常: {type(e).__name__}: {e}")
        await asyncio.sleep(60)


def start() -> None:
    global _supervisor_task
    if _supervisor_task is None or _supervisor_task.done():
        _supervisor_task = asyncio.create_task(_supervisor())
        log.info("[EMAILPOOL] 实时事件桥已启动")


async def stop() -> None:
    global _supervisor_task
    if _supervisor_task and not _supervisor_task.done():
        _supervisor_task.cancel()
    _supervisor_task = None
    for cli in list(_clients.values()):
        await cli.stop()
    _clients.clear()
