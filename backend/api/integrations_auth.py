"""REST for signing in to an integration from Automate > Integrations (owner, 2026-12-01).

  GET  /api/integrations/{id}/oauth              provider, scopes, whether a client id is set (never its value), and
                                                 the redirect address to register with the provider
  POST /api/integrations/{id}/oauth/start {client_id?, client_secret?}
                                                 keep the client in the keyring, open the provider's sign-in in the
                                                 browser, wait in the background; the result arrives as the WebSocket
                                                 frame integration_oauth_callback / _error (backend/integrations/oauth_flow)
  POST /api/integrations/{id}/oauth/open         open THAT flow's sign-in page in the default browser again (only the
                                                 address the running flow built - never one the page sends)
  GET  /api/integrations/oauth/callback/{id}     the provider's redirect (loopback): hands code + state to the flow
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from backend.integrations import oauth_flow

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


@router.get("/{integration_id}/oauth")
def oauth_info(integration_id: str):
    try:
        return oauth_flow.info(integration_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/{integration_id}/oauth/start")
async def oauth_start(integration_id: str, body: Dict[str, Any]):
    try:
        return await oauth_flow.start(integration_id, str(body.get("client_id") or ""), str(body.get("client_secret") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/{integration_id}/oauth/open")
def oauth_open(integration_id: str):
    from backend.integrations.auth_handlers import open_in_default_browser

    url = oauth_flow.handler().auth_urls.get(integration_id)
    if not url:
        raise HTTPException(409, "no sign-in is waiting: press Connect first")
    return {"opened": open_in_default_browser(url)}


_PAGE = ("<!doctype html><meta charset=utf-8><title>IRIS</title><body style='font:15px system-ui;background:#0b0d12;"
         "color:#e6e8ee;display:grid;place-items:center;height:100vh;margin:0'><div>{}</div></body>")


@router.get("/oauth/callback/{integration_id}", response_class=HTMLResponse)
async def oauth_callback(integration_id: str, request: Request):
    ok = await oauth_flow.callback(integration_id, str(request.url))
    msg = ("Signed in. You can close this tab and go back to IRIS." if ok and "error=" not in str(request.url)
           else "This sign-in link is not valid any more (or it was refused). Start it again from IRIS.")
    return HTMLResponse(_PAGE.format(msg), status_code=200 if ok else 400)
