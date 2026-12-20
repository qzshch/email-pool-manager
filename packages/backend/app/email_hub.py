# -*- coding: utf-8 -*-
"""邮箱池 WebSocket 事件分发中心。

- 前端通过 /api/ws/emails 连接，后端在有变化时主动推送（不轮询）。
- hub.push() 供同步/异步代码使用；无客户端时不占用任何资源。
"""
import asyncio
from typing import Optional

from fastapi import WebSocket


class EmailHub:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock: Optional[asyncio.Lock] = None

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)
        try:
            await ws.send_json({"type": "hello"})
        except Exception:
            self.disconnect(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, payload: dict) -> None:
        if not self._clients:
            return
        async with self._get_lock():
            for ws in list(self._clients):
                try:
                    await ws.send_json(payload)
                except Exception:
                    self.disconnect(ws)

    def push(self, payload: dict) -> None:
        """有客户端且有运行中事件循环时调度广播；否则直接返回。"""
        if not self._clients:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self.broadcast(payload))


hub = EmailHub()
