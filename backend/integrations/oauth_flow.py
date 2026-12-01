"""OAuth sign-in for Gmail / Outlook / Discord, started from the app (owner, 2026-12-01: "connect it").

What was missing (found 2026-12-01): OAuth2Handler (auth_handlers.py) could run the whole flow - PKCE, state check,
token exchange, encrypted storage - but nothing STARTED it, it needed a client id from an environment variable, and
its redirect was the `iris://` deep link, which only the packaged desktop shell receives.

  * The client id / secret: entered once in the app, kept in the OS keyring (service "iris",
    "oauth:<provider>:client_id" / ":client_secret"); the registry's environment variable stays as the fallback.
    The owner creates the client with the provider (a "Desktop app" client at Google, a public client at Microsoft,
    an application at Discord) and registers the redirect address below.
  * The redirect: a LOOPBACK address on this backend, http://127.0.0.1:<port>/api/integrations/oauth/callback/<id>
    (the standard for desktop apps; it works in the browser and in the desktop shell).
  * ONE handler for start and callback (its pending states live on the instance).
  * The flow runs in the background (it waits up to 5 minutes for the browser); the result reaches the panel as the
    WebSocket frames the IntegrationsContext already handles: integration_oauth_callback (success - the integration
    is then enabled) or integration_oauth_callback_error.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

KEYRING_SERVICE = "iris"
_handler = None
_running: Dict[str, asyncio.Task] = {}
# the last outcome of each integration's sign-in, for the form to read (it polls info(); a WebSocket push can be
# missed - live 2026-12-01 the form kept saying "sign in..." after the flow had already failed)
_results: Dict[str, Dict[str, Any]] = {}


def _forget_secret(provider: str) -> None:
    import keyring

    try:
        keyring.delete_password(KEYRING_SERVICE, f"oauth:{provider}:client_secret")
    except Exception:  # noqa: BLE001 - nothing stored
        pass


def _check_secret(provider: str, secret: str) -> None:
    """A Google client secret is not the client ID (live 2026-12-01: the ID was pasted as the secret -> Google
    answered 401 invalid_client). ValueError with the fix in plain words."""
    if provider == "google" and secret.endswith(".apps.googleusercontent.com"):
        raise ValueError("That is the client ID, not the client secret. In Google Cloud console > Credentials > your "
                         "OAuth client, copy the Client secret (it starts with GOCSPX-).")


def handler():
    global _handler
    if _handler is None:
        from backend.integrations.auth_handlers import OAuth2Handler
        from backend.integrations.credential_store import get_credential_store

        _handler = OAuth2Handler(get_credential_store())
    return _handler


def redirect_uri(integration_id: str) -> str:
    port = os.environ.get("IRIS_BACKEND_PORT", "8090")
    return f"http://127.0.0.1:{port}/api/integrations/oauth/callback/{integration_id}"


def _oauth(config) -> Dict[str, Any]:
    o = getattr(config, "oauth", None)
    if o is not None and not isinstance(o, dict):
        o = o.to_dict() if hasattr(o, "to_dict") else vars(o)
    return o or (config.to_dict().get("oauth") if hasattr(config, "to_dict") else {}) or {}


def client(provider: str, env_name: Optional[str], o: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """{client_id, client_secret}. The id: the keyring (an owner override), else the id IRIS ships in the registry
    (`oauth.client_id` - public by design), else the registry's environment variable. The secret: the keyring, else
    the build-time environment variable (`oauth.client_secret_env`) - never the registry or git. "" when absent."""
    import keyring

    o = o or {}
    cid = keyring.get_password(KEYRING_SERVICE, f"oauth:{provider}:client_id") or str(o.get("client_id") or "")
    if not cid and env_name:
        cid = os.environ.get(env_name, "")
    sec = keyring.get_password(KEYRING_SERVICE, f"oauth:{provider}:client_secret") or ""
    if not sec and o.get("client_secret_env"):
        sec = os.environ.get(str(o["client_secret_env"]), "")
    return {"client_id": cid.strip(), "client_secret": sec.strip()}


def info(integration_id: str) -> Dict[str, Any]:
    """What the sign-in form needs: provider, whether a client id is set (never its value), the redirect to register."""
    from backend.integrations.registry_loader import get_registry_loader

    config = get_registry_loader().get_integration(integration_id)
    if config is None:
        raise ValueError(f"no integration {integration_id}")
    o = _oauth(config)
    provider = str(o.get("provider") or "")
    c = client(provider, o.get("client_id_env"), o)
    return {"integration_id": integration_id, "provider": provider, "scopes": o.get("scopes") or [],
            "client_id_set": bool(c["client_id"]), "client_secret_set": bool(c["client_secret"]),
            # Google's token exchange needs the secret even for a Desktop app client
            "client_secret_needed": provider == "google",
            "client_id_builtin": bool(o.get("client_id")),
            "redirect_uri": redirect_uri(integration_id), "running": integration_id in _running,
            "result": _results.get(integration_id)}


async def _broadcast(kind: str, payload: Dict[str, Any]) -> None:
    try:
        from backend.utils.memory_live import ws_broadcast

        ws_broadcast({"type": kind, "payload": payload})
    except Exception as exc:  # noqa: BLE001
        logger.warning("[oauth_flow] push failed %s: %r", kind, exc)


async def _run(integration_id: str, config, provider: str, cid: str, secret: str) -> None:
    from backend.integrations.lifecycle_manager import get_lifecycle_manager

    try:
        await handler().authenticate(integration_id, config, client_id=cid, client_secret=secret or None,
                                     redirect_uri=redirect_uri(integration_id))
        ok = await get_lifecycle_manager().enable(integration_id)
        state = get_lifecycle_manager().get_state(integration_id)
        err = getattr(state, "error_message", None) if not ok else None
        logger.info("[oauth_flow] %s signed in; enabled=%s %s", integration_id, ok, err or "")
        _results[integration_id] = ({"status": "ok", "at": time.time()} if ok else
                                    {"status": "error", "at": time.time(),
                                     "error": f"Signed in, but the {integration_id} server did not start: {err or 'unknown error'}"})
        if ok:
            await _broadcast("integration_oauth_callback", {"status": "success", "integration_id": integration_id})
        else:
            await _broadcast("integration_oauth_callback_error", {
                "integration_id": integration_id,
                "error": f"signed in, but the {integration_id} server did not start: {err or 'unknown error'}"})
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - every outcome reaches the panel
        logger.warning("[oauth_flow] %s sign-in failed: %r", integration_id, exc)
        msg = str(exc)[:300]
        if "invalid_client" in msg:
            # the provider refused the client id + secret pair: forget the secret so the form asks for it again
            _forget_secret(provider)
            msg = ("Google refused the client secret (invalid_client). Enter the Client secret again - it starts with "
                   "GOCSPX- (Google Cloud console > Credentials > your OAuth client)." if provider == "google" else
                   f"{provider} refused the client credentials (invalid_client): enter the client secret again.")
        _results[integration_id] = {"status": "error", "at": time.time(), "error": msg}
        await _broadcast("integration_oauth_callback_error", {"integration_id": integration_id, "error": msg})
    finally:
        _running.pop(integration_id, None)


async def start(integration_id: str, client_id: str = "", client_secret: str = "") -> Dict[str, Any]:
    """Store a client id/secret given here (keyring), then run the flow in the background. ValueError when no client
    id is known. Returns info() with running = True."""
    import keyring

    from backend.integrations.registry_loader import get_registry_loader

    config = get_registry_loader().get_integration(integration_id)
    if config is None:
        raise ValueError(f"no integration {integration_id}")
    o = _oauth(config)
    provider = str(o.get("provider") or "")
    if not provider:
        raise ValueError(f"{integration_id} does not sign in with OAuth")
    if client_id.strip():
        keyring.set_password(KEYRING_SERVICE, f"oauth:{provider}:client_id", client_id.strip())
    if client_secret.strip():
        _check_secret(provider, client_secret.strip())
        keyring.set_password(KEYRING_SERVICE, f"oauth:{provider}:client_secret", client_secret.strip())
    c = client(provider, o.get("client_id_env"), o)
    if c["client_secret"]:
        try:
            _check_secret(provider, c["client_secret"])
        except ValueError:
            _forget_secret(provider)        # a wrong value stored earlier: the form asks again
            raise
    if provider == "google" and not c["client_secret"]:
        raise ValueError("Google needs the client secret too (enter it once; it stays in this computer's keyring)")
    if not c["client_id"]:
        raise ValueError(f"a {provider} OAuth client id is needed first")
    old = _running.pop(integration_id, None)
    if old and not old.done():
        old.cancel()
    _results.pop(integration_id, None)
    _running[integration_id] = asyncio.get_running_loop().create_task(
        _run(integration_id, config, provider, c["client_id"], c["client_secret"]))
    # the flow builds its sign-in address at once: hand it to the app, which shows it as a link
    url = None
    for _ in range(40):
        await asyncio.sleep(0.05)
        url = handler().auth_urls.get(integration_id)
        if url:
            break
    return {**info(integration_id), "auth_url": url}


async def callback(integration_id: str, url: str) -> bool:
    return await handler().handle_callback(url)
