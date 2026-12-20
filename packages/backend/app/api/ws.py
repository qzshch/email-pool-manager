from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..email_hub import hub as email_hub
from ..log_manager import log_manager

router = APIRouter()


@router.websocket("/api/ws/logs")
async def ws_logs(ws: WebSocket):
    await log_manager.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        log_manager.disconnect(ws)
    except:
        log_manager.disconnect(ws)


@router.websocket("/api/ws/emails")
async def ws_emails(ws: WebSocket):
    """邮箱池实时事件：mail（新邮件/最后邮件时间）、task（任务进度）、refresh（数据变化）。"""
    await email_hub.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        email_hub.disconnect(ws)
    except Exception:
        email_hub.disconnect(ws)
