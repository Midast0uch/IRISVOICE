"""Messages INTO IRIS from integration servers (backend/channels/integration_inbox; owner, 2026-12-01).

  POST /api/channels/discord/message      the Discord server's messages (header X-IRIS-Inbox: the per-start key)
  GET  /api/channels/discord/users        who has written to the bot, and who may talk to IRIS
  POST /api/channels/discord/users/{id} {allowed}
  GET  /api/channels/discord/invite       the link that adds the bot to a server (from the stored application id)
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException

from backend.channels import integration_inbox

router = APIRouter(prefix="/api/channels", tags=["channels"])

# View channels, send messages, send in threads, read history, add reactions, create public threads
_DISCORD_PERMISSIONS = 1024 | 2048 | 274877906944 | 65536 | 64 | 34359738368


@router.post("/discord/message")
async def discord_message(body: Dict[str, Any], x_iris_inbox: Optional[str] = Header(default=None)):
    if not integration_inbox.check(x_iris_inbox):
        raise HTTPException(403, "not the Discord server of this IRIS")
    return await integration_inbox.discord_message(body)


@router.get("/discord/users")
def discord_users():
    return {"users": integration_inbox.users()}


@router.post("/discord/users/{user_id}")
def discord_user_allow(user_id: str, body: Dict[str, Any]):
    try:
        return {"users": integration_inbox.set_allowed(user_id, bool(body.get("allowed")))}
    except KeyError as exc:
        raise HTTPException(404, "that user has not written to the bot") from exc


@router.get("/discord/invite")
async def discord_invite():
    from backend.integrations.credential_store import get_credential_store

    store = get_credential_store()
    if not await store.exists("discord"):
        return {"invite_url": None, "why": "the Discord bot is not set up yet"}
    cred = (await store.load("discord")).to_dict()
    app_id = str(cred.get("application_id") or "").strip()
    if not app_id.isdigit():
        return {"invite_url": None, "why": "add the bot's Application ID (Developer Portal > General Information)"}
    return {"invite_url": f"https://discord.com/oauth2/authorize?client_id={app_id}&scope=bot&permissions={_DISCORD_PERMISSIONS}"}
