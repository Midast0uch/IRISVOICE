"""`browser_open` / `browser_observe` / `browser_act` â€” the agent drives a real page.

docs/specs/websearch-vision-browser REQ-4 / REQ-5, design D6. The agent gets ONE live
Playwright page per conversation, built on ``BrowserSession`` (no second browser
class): ``browser_open`` loads a URL, ``browser_observe`` lists what can be
clicked or typed into (Set-of-Marks), ``browser_act`` does it with real mouse and
keyboard input while the overlay shows the cursor arriving first.

WHY ONE HOST LOOP. The DER loop runs every tool call on a fresh event loop
(``tool_decision._run_async``), and a Playwright object only works on the loop
that created it (measured 2026-09-30: a session held open on one loop made the
pool's next user on another loop HANG). A session that must outlive one tool call
therefore lives on the ONE browser host loop (``vision.browser_host``), and every
tool call marshals onto it. The same loop hosts the crawl pool's Chromium, so the
backend runs ONE Chromium; each conversation gets its own BrowserContext.

Bounded: at most ``IRIS_BROWSER_MAX_SESSIONS`` sessions (default 2, LRU-closed),
each idle-closed after ``_IDLE_TTL_S``; the pool stops the Chromium when idle.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import threading
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from backend.agent.tools import click_safety
from backend.vision.browser_host import get_browser_host

logger = logging.getLogger(__name__)

Emit = Callable[[str, dict], None]

_MAX_SESSIONS = max(1, int(os.environ.get("IRIS_BROWSER_MAX_SESSIONS", "2")))
_IDLE_TTL_S = 300.0
_REAP_EVERY_S = 30.0
# Whole-call ceilings. open: cold Chromium launch + navigation; the others are
# one DOM round trip plus the settle.
_OPEN_TIMEOUT_S = 120.0
_OBSERVE_TIMEOUT_S = 30.0
# browser_read: one DOM round trip for the main text and the links.
_READ_TIMEOUT_S = 30.0
_READ_MAX_CHARS = 200_000
# act = the input itself (60 s) + the click-safety gate's Brain judge and the
# user's answer window, so a question never eats the action's own time.
_ACT_TIMEOUT_S = 60.0 + click_safety.JUDGE_TIMEOUT_S + click_safety.ASK_TIMEOUT_S
# browser_explore: the whole read of the related pages, and one page's navigation.
_EXPLORE_TIMEOUT_S = 30.0
# How long a CAPTCHA hand-over waits for the user (the ask card's own timeout).
_TAKEOVER_WAIT_S = 180.0
# How long an agent action waits for the user to hand the live page back.
_HAND_BACK_WAIT_S = 90.0
_EXPLORE_MAX_PAGES = 5
_EXPLORE_NAV_MS = 8_000
_EXPLORE_PASSAGE_CHARS = 400
_LINKS_JS = (
    "() => Array.from(document.querySelectorAll('a[href]')).slice(0, 300)"
    ".map(a => [a.href, (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 120)])"
)
# Round 6 gate-gap fix (2026-11-19): the old selector was
# `article || main || body`. On a LIST page (books.toscrape.com, 20
# `<article class=product_pod>` cards, no `<main>`) it returned ONLY THE FIRST
# card - "A Light in the ... Â£51.77" (48 chars). The tool model could not see
# the other 19 prices, so it spent 3-6 scripts re-opening, re-reading and
# inspecting before it could compute a top-5 total. browser_observe already
# handles this case (browser_session._OBSERVE_JS): an <article> counts as the
# content only when it is the ONLY one; otherwise the body minus its chrome is
# the content. Align browser_read with that rule so one read returns the whole
# listing. Bounded downstream by browser_read's max_chars cap.
_MAIN_TEXT_JS = r"""() => {
  const CHROME = 'nav, aside, header, footer, [role=navigation], [role=banner], ' +
    '[role=contentinfo], [role=complementary]';
  let main = null;
  for (const s of ['main', '[role=main]', '#mw-content-text', '#content']) {
    main = document.querySelector(s);
    if (main) break;
  }
  if (!main && document.querySelectorAll('article').length === 1) {
    main = document.querySelector('article');
  }
  let text = '';
  if (main) {
    text = main.innerText || '';
  } else {
    text = document.body ? (document.body.innerText || '') : '';
    document.querySelectorAll(CHROME).forEach(c => {
      const t = c.innerText || '';
      if (t.length > 20) text = text.replace(t, ' ');
    });
  }
  return text;
}"""
# A long interactive task takes many steps; the defaults for vision sessions
# (12 actions / 60 s) are sized for a reading pass, not for this.
_SESSION_MAX_ACTIONS = 150
_SESSION_MAX_WALL_MS = 900_000
# Ceiling on the base64 marked screenshot carried in a tool result.
_MAX_IMAGE_B64 = 600_000


@dataclass
class _Entry:
    session: Any
    emit: Optional[Emit] = None
    last_used: float = field(default_factory=time.monotonic)
    # Elements the click-safety gate refused (or the user declined) in this task:
    # the agent must not retry the same one. Bounded.
    refused: "deque[str]" = field(default_factory=lambda: deque(maxlen=64))


class _BrowserRuntime:
    """The agent's browser sessions, hosted on the shared browser host loop.

    ``sessions`` is touched ONLY from the host loop, so it needs no lock; ``run``
    is the single way in from any other loop. The Chromium is the pool's - one per
    backend process - and each conversation gets its own BrowserContext from it.
    """

    def __init__(self) -> None:
        self._reaper_started = False
        self.sessions: "OrderedDict[str, _Entry]" = OrderedDict()

    def loop(self) -> asyncio.AbstractEventLoop:
        loop = get_browser_host().loop()
        if not self._reaper_started:
            self._reaper_started = True
            asyncio.run_coroutine_threadsafe(self._reap_forever(), loop)
        return loop

    async def run(self, coro: Any, timeout: float) -> Any:
        """Run ``coro`` on the host loop from any loop; cancel it on timeout."""
        self.loop()
        return await get_browser_host().run(coro, timeout)

    # â”€â”€ session lifecycle (loop thread only) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    async def close_entry(self, conv: str, reason: str) -> None:
        """Close one conversation's session and tell the panel the run is over.
        The shared Chromium stays up: the pool's idle watchdog stops it when no
        crawl or session needs it. Never raises."""
        entry = self.sessions.pop(conv, None)
        if entry is None:
            return
        session = entry.session
        _emit(entry.emit, "CRAWLER_COMPLETE", {
            "query": session.url, "summary": f"browser session closed ({reason})",
            "page_count": getattr(session, "_frames_published", 0),
            "job_id": getattr(session, "_job_id", ""),
            "source": "browser",
        })
        try:
            await session.close()
        except Exception as exc:  # noqa: BLE001
            logger.debug("[browser_tools] session close conv=%s: %s", conv, exc)
        logger.info("[browser_tools] session closed conv=%s reason=%s", conv, reason)

    async def _reap_forever(self) -> None:
        while True:
            await asyncio.sleep(_REAP_EVERY_S)
            try:
                now = time.monotonic()
                for conv, entry in list(self.sessions.items()):
                    # A page the USER holds is not idle: no tool call touches
                    # it while they solve a CAPTCHA or browse, and closing it
                    # under them would lose their work.
                    if entry.session.user_has_control():
                        entry.last_used = now
                        continue
                    if now - entry.last_used > _IDLE_TTL_S:
                        await self.close_entry(conv, "idle")
            except Exception as exc:  # noqa: BLE001 â€” the reaper must not die
                logger.debug("[browser_tools] reaper: %s", exc)


_RT = _BrowserRuntime()


def has_open_page(conversation_id: str) -> bool:
    """True when this conversation already has a live browser page (Round 6 fix (b)).

    A best-effort, read-only membership test on the runtime's session map. The map is
    written only on the browser host loop; a dict membership read is atomic under the
    GIL and never mutates it, so this is safe to call from a node thread. It lets a
    browser code node read the ALREADY-OPEN page for its ground without issuing a
    browser_open (which would lose the page's state on a needs-sight re-run)."""
    try:
        return bool(conversation_id) and conversation_id in _RT.sessions
    except Exception:  # noqa: BLE001 - a ground probe never blocks a node
        return False


def _emit(emit: Optional[Emit], event: str, payload: dict) -> None:
    """Forward one crawl-vocabulary event; a dead frontend never fails a tool."""
    if emit is None:
        return
    try:
        emit(event, payload)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[browser_tools] emit %s failed: %s", event, exc)


def _normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url or any(c.isspace() for c in url):
        return ""
    if "://" not in url:
        url = "https://" + url
    return url if url.lower().startswith(("http://", "https://")) else ""


def _https_first(url: str) -> str:
    """The https form of a public http:// address ("" when it does not apply).

    Live 2026-10-12: the model opened http://books.toscrape.com - the main
    document took 33.8 s and every sub-resource 6-11 s over plain http on this
    network; over https the same page loaded in 0.5 s. Loopback, private and
    bare-IP hosts keep their scheme (a local dev server has no TLS)."""
    if not url.lower().startswith("http://"):
        return ""
    try:
        import ipaddress
        from urllib.parse import urlsplit

        host = (urlsplit(url).hostname or "").lower()
        if not host or host == "localhost" or host.endswith((".localhost", ".local", ".test")):
            return ""
        try:
            ipaddress.ip_address(host)
            return ""  # a bare IP: keep http
        except ValueError:
            pass
        return "https://" + url[len("http://"):]
    except Exception:  # noqa: BLE001 - keep the address as given
        return ""


async def _egress_error(url: str) -> str:
    """Why the egress guard refuses ``url``, or "" â€” the same gate the crawler and
    screenshot_page use, so this tool is no way around it."""
    try:
        from backend.proxy.egress_guard import EgressRefused, acheck_url
    except ImportError:
        return ""
    try:
        await acheck_url(url)
    except EgressRefused as refused:
        logger.info("[browser_tools] egress refused %s: %s", url, refused)
        return "that address is not allowed"
    except Exception as exc:  # noqa: BLE001 â€” a guard error must not open the gate
        logger.warning("[browser_tools] egress guard errored for %s: %s", url, exc)
        return "could not verify that address"
    return ""


def _vision_live_sync() -> bool:
    """True when a vision model can look at the marked screenshot right now."""
    from backend.agent.inference.router import resolve_vision_client

    resolution, client = resolve_vision_client()
    if resolution is not None and getattr(resolution, "tier", "") in ("brain", "tool"):
        return True  # an already-live provider
    if resolution is not None and getattr(resolution, "requires_load", False) and client is not None:
        # V5/V8: the chosen vision model loads into the empty slot now. This
        # runs on the probe's own daemon thread (no event loop), so the load
        # may block it; observes meanwhile go without a screenshot.
        return bool(client.start())
    return bool(client is not None and client.health_check())


# The probe can make HTTP calls to local model servers. It runs on its OWN
# daemon thread, never the loop's default executor: a probe abandoned by the
# 3 s bound there was still joined when the per-call loop closed, so a slow
# probe held the tool call anyway (it hung the Wave B tests at teardown).
# The answer is cached so each observe does not probe again.
_VISION_TTL_S = 60.0
_VISION_WAIT_S = 3.0
_vision_lock = threading.Lock()
_vision_state: Dict[str, Any] = {"at": 0.0, "value": False, "probing": False}


def _vision_probe_thread() -> None:
    try:
        value = _vision_live_sync()
    except Exception as exc:  # noqa: BLE001 â€” no vision is the safe answer
        logger.debug("[browser_tools] vision probe failed: %s", exc)
        value = False
    with _vision_lock:
        _vision_state.update(at=time.monotonic(), value=bool(value), probing=False)


async def _vision_live() -> bool:
    """Cached vision liveness. Waits at most _VISION_WAIT_S for a fresh probe,
    then answers False (degrades the marked screenshot, never cancels the probe)."""
    deadline = time.monotonic() + _VISION_WAIT_S
    started_here = False
    while True:
        with _vision_lock:
            fresh = time.monotonic() - _vision_state["at"] < _VISION_TTL_S
            if fresh:
                return bool(_vision_state["value"])
            if not _vision_state["probing"]:
                _vision_state["probing"] = True
                started_here = True
                threading.Thread(
                    target=_vision_probe_thread, daemon=True, name="iris-vision-probe",
                ).start()
            elif not started_here:
                # An EARLIER call started this probe and already waited for it
                # (e.g. a 2-min vision model autoload): answer the last value
                # now. Live run A5: every observe paid the full 3 s.
                return bool(_vision_state["value"])
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(0.1)


def _fail(error: str) -> Dict[str, Any]:
    return {"success": False, "error": error}


def _label(mark: Optional[dict]) -> str:
    if not mark:
        return ""
    return f'{mark.get("role", "element")} "{mark.get("name", "")}"'.strip()


# â”€â”€ public tool entry points (any loop) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


async def browser_open(conversation_id: str, url: str, emit: Optional[Emit] = None) -> Dict[str, Any]:
    """Open ``url`` in this conversation's live browser (starting it if needed)."""
    url = _normalize_url(url)
    if not url:
        return _fail("browser_open needs an http(s) url")
    refused = await _egress_error(url)
    if refused:
        return _fail(refused)
    held = await _wait_for_hand_back(conversation_id)
    if held:
        return {**_fail(held), "waiting_for_user": True}
    try:
        secure = _https_first(url)
        if secure:
            res = await _RT.run(_do_open(conversation_id, secure, emit), _OPEN_TIMEOUT_S)
            if not (isinstance(res, dict) and res.get("success")):
                logger.info("[browser_tools] https form failed conv=%s url=%s: %s - trying http",
                            conversation_id, secure, (res or {}).get("error"))
                res = await _RT.run(_do_open(conversation_id, url, emit), _OPEN_TIMEOUT_S)
        else:
            res = await _RT.run(_do_open(conversation_id, url, emit), _OPEN_TIMEOUT_S)
        res = await _with_wall_takeover(conversation_id, res)
        return await _with_observation(conversation_id, res, emit)
    except asyncio.TimeoutError:
        return _fail(f"browser unavailable: opening {url} timed out")
    except Exception as exc:  # noqa: BLE001
        logger.warning("[browser_tools] open failed conv=%s: %s", conversation_id, exc)
        return _fail(f"browser unavailable: {str(exc)[:200]}")


async def _with_observation(conv: str, res: Dict[str, Any], emit: Optional[Emit]) -> Dict[str, Any]:
    """Append the page's observation to a successful open / page-changing act.

    Live 2026-10-02 run A8: 51 tool calls for one lookup - 23 were
    browser_observe, almost each one right after an open or an act whose
    result said only "call browser_observe". One call now returns both. A
    failed observe leaves the result as it was (the model can still observe).
    """
    if not (isinstance(res, dict) and res.get("success")):
        return res
    try:
        want_image = await _vision_live()
        obs = await _RT.run(_do_observe(conv, want_image, emit), _OBSERVE_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 - the action stands without the list
        logger.debug("[browser_tools] attached observe failed conv=%s: %s", conv, exc)
        return res
    if not (isinstance(obs, dict) and obs.get("success")):
        return res
    out = dict(res)
    head = str(res.get("content") or "").replace(
        " Call browser_observe to see what you can click or type into.", "").replace(
        " The page changed; call browser_observe again to renumber the elements.",
        " The page changed.")
    out["content"] = "\n".join((head, str(obs.get("content") or "")))
    for key in ("marks", "marks_seq", "marked_screenshot"):
        if key in obs:
            out[key] = obs[key]
    return out


# The browser panel's last reported size (CSS px): a session opened later starts
# in the panel's shape instead of waiting for the panel to report again.
_PANEL_SIZE: Dict[str, int] = {}


async def fit_live_viewport(run_id: str, width: Any, height: Any) -> Optional[dict]:
    """The panel reported its size: give the live page that shape (any loop)."""
    try:
        w, h = int(width), int(height)
    except (TypeError, ValueError):
        return None
    if w < 120 or h < 120:
        return None
    _PANEL_SIZE.update(width=w, height=h)

    async def _fit() -> Optional[dict]:
        for entry in list(_RT.sessions.values()):
            if getattr(entry.session, "_job_id", None) == run_id:
                # An agent action holds the page: the size is stored above and
                # the next observe applies it (_do_observe). Waiting here held
                # the WS handler 20 s and then dropped the fit for good - the
                # page stayed 1366x768 in a tall panel (live run
                # browser-c9f117159a4f, 2026-10-12).
                if entry.session._action_lock.locked():
                    return None
                return await entry.session.fit_viewport_to_panel(w, h)
        return None

    try:
        return await _RT.run(_fit(), 20.0)
    except Exception as exc:  # noqa: BLE001 - the page keeps its old size
        logger.debug("[browser_tools] viewport fit run=%s: %s", run_id, exc)
        return None


def _same_page(a: str, b: str) -> bool:
    norm = lambda u: (u or "").strip().rstrip("/").split("#")[0].lower()  # noqa: E731
    return norm(a) == norm(b)


async def live_page_screenshot(conv: str, url: str = "") -> Optional[bytes]:
    """A picture of the agent's LIVE page when it is the page asked for (or no
    address was given): what the agent sees - signed in, clicked through,
    scrolled - with no second browser. None when there is no such live page."""

    async def _shot() -> Optional[bytes]:
        entry = _RT.sessions.get(conv)
        if entry is None or not entry.session.available():
            return None
        page_url = str(getattr(entry.session._page, "url", "") or entry.session.url)
        if url and not _same_page(url, page_url):
            return None
        return await entry.session.screenshot()

    try:
        return await _RT.run(_shot(), 20.0)
    except Exception as exc:  # noqa: BLE001 - the caller opens its own page
        logger.debug("[browser_tools] live screenshot conv=%s: %s", conv, exc)
        return None


async def _held_by_user(conv: str) -> bool:
    entry = _RT.sessions.get(conv)
    return bool(entry is not None and entry.session.user_has_control())


async def _wait_for_hand_back(conv: str) -> Optional[str]:
    """While the user holds the live page ("Pause IRIS"), the agent WAITS for
    "Resume IRIS" instead of failing at once. Live 2026-10-12: the act failed in
    67 ms and the reply said "the click action failed" - the user could not
    tell they were the reason. Bounded; returns the message to report when the
    user still holds the page, else None."""
    deadline = time.monotonic() + _HAND_BACK_WAIT_S
    try:
        while await _RT.run(_held_by_user(conv), 5.0):
            if time.monotonic() >= deadline:
                return ("The user is still controlling the browser. Ask them to press "
                        "'Resume IRIS' in the browser panel, then try again.")
            await asyncio.sleep(1.0)
    except Exception as exc:  # noqa: BLE001 - the session's own guard still refuses
        logger.debug("[browser_tools] hand-back wait conv=%s: %s", conv, exc)
    return None


async def _with_wall_takeover(conv: str, res: Dict[str, Any]) -> Dict[str, Any]:
    """Hand a CAPTCHA page to the user before the agent reads it (REQ-10).

    The crawler's vision path always did this; the agent's own browser tools
    never checked, so a challenge page reached the model as page text and the
    panel's takeover surface had nothing to show. CAPTCHA only: the login
    heuristic matches any page with "Log in" in its header (every Wikipedia
    page) - a login form is the agent's to report, not a reason to stop.
    """
    if not (isinstance(res, dict) and res.get("success")):
        return res
    try:
        out = await _RT.run(_do_wall_takeover(conv), _TAKEOVER_WAIT_S + 30.0)
    except Exception as exc:  # noqa: BLE001 - the page result stands without it
        logger.warning("[browser_tools] wall check failed conv=%s: %s", conv, exc)
        return res
    if not out:
        return res
    kind, cleared = out
    note = (" The page showed a CAPTCHA; the user solved it in the browser panel."
            if cleared else
            " The page shows a CAPTCHA. The user was asked to solve it in the browser "
            "panel and did not; do not try to solve it yourself.")
    return {**res, "content": str(res.get("content") or "") + note,
            "wall": kind, "wall_cleared": cleared}


async def _do_wall_takeover(conv: str) -> "Optional[tuple]":
    entry = _RT.sessions.get(conv)
    if entry is None:
        return None
    wall = await entry.session.detect_wall()
    if wall is None or wall.value != "captcha":
        return None
    logger.info("[browser_tools] CAPTCHA on the page conv=%s - asking the user", conv)
    cleared = await entry.session.request_takeover(wall, timeout_seconds=int(_TAKEOVER_WAIT_S))
    return wall.value, bool(cleared)


async def browser_observe(conversation_id: str, emit: Optional[Emit] = None) -> Dict[str, Any]:
    """List the page's interactive elements, numbered (Set-of-Marks)."""
    want_image = await _vision_live()
    try:
        return await _RT.run(_do_observe(conversation_id, want_image, emit), _OBSERVE_TIMEOUT_S)
    except asyncio.TimeoutError:
        return _fail("browser_observe timed out")
    except Exception as exc:  # noqa: BLE001
        return _fail(f"browser_observe failed: {str(exc)[:200]}")


async def browser_read(
    conversation_id: str, max_chars: Any = _READ_MAX_CHARS, emit: Optional[Emit] = None,
) -> Dict[str, Any]:
    """The open page's main text plus its links, capped at ``max_chars``.

    Read only: no screenshot, no marks, no navigation, no action. For a code
    node that processes the page in a script (the menu path uses observe)."""
    try:
        return await _RT.run(_do_read(conversation_id, max_chars, emit), _READ_TIMEOUT_S)
    except asyncio.TimeoutError:
        return _fail("browser_read timed out")
    except Exception as exc:  # noqa: BLE001
        return _fail(f"browser_read failed: {str(exc)[:200]}")


async def browser_act(
    conversation_id: str, action: str, element_id: Any = None, text: Optional[str] = None,
    emit: Optional[Emit] = None, name: Optional[str] = None,
) -> Dict[str, Any]:
    """click | type | select | scroll | back | press on the live page.

    ``name``: a click with no ``element_id`` may name its target by visible label.
    """
    held = await _wait_for_hand_back(conversation_id)
    if held:
        return {**_fail(held), "waiting_for_user": True}
    try:
        named = {"name": name} if name else {}  # the plain call keeps its old shape
        res = await _RT.run(
            _do_act(conversation_id, action, element_id, text, emit, **named), _ACT_TIMEOUT_S)
        if isinstance(res, dict) and res.get("changed"):
            res = await _with_wall_takeover(conversation_id, res)
            res = await _with_observation(conversation_id, res, emit)
        return res
    except asyncio.TimeoutError:
        return _fail(f"browser_act {action} timed out")
    except Exception as exc:  # noqa: BLE001
        return _fail(f"browser_act failed: {str(exc)[:200]}")


async def browser_explore(
    conversation_id: str, goal: str, max_pages: Any = 5, emit: Optional[Emit] = None,
) -> Dict[str, Any]:
    """Read the goal-relevant same-site pages linked from the live page (read-only)."""
    goal = (goal or "").strip()
    if not goal:
        return _fail("browser_explore needs a goal")
    try:
        pages = max(1, min(int(max_pages or _EXPLORE_MAX_PAGES), _EXPLORE_MAX_PAGES))
    except (TypeError, ValueError):
        pages = _EXPLORE_MAX_PAGES
    try:
        return await _RT.run(_do_explore(conversation_id, goal, pages, emit), _EXPLORE_TIMEOUT_S + 5.0)
    except asyncio.TimeoutError:
        return _fail("browser_explore timed out")
    except Exception as exc:  # noqa: BLE001
        return _fail(f"browser_explore failed: {str(exc)[:200]}")


async def close_conversation_browser(conversation_id: str) -> None:
    """Close a conversation's browser session (conversation end). Never raises."""
    try:
        await _RT.run(_RT.close_entry(conversation_id, "conversation ended"), 30.0)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[browser_tools] close conv=%s: %s", conversation_id, exc)


def handoff_hint(urls: Any) -> str:
    """The crawl's hand-off to the session (AC4.6): a page the crawl could not
    read is named to the agent together with the tool that can open it."""
    picked = [u for u in (urls or []) if isinstance(u, str) and u.startswith("http")][:3]
    if not picked:
        return ""
    return (
        "If a page only works in a real browser, open it with browser_open(url=...) "
        "and drive it with browser_observe / browser_act: " + ", ".join(picked) + "."
    )


# â”€â”€ loop-thread implementations â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


def _touch(conv: str, emit: Optional[Emit]) -> Optional[_Entry]:
    entry = _RT.sessions.get(conv)
    if entry is not None:
        entry.last_used = time.monotonic()
        if emit is not None:
            entry.emit = emit
        _RT.sessions.move_to_end(conv)  # LRU order: newest last
    return entry


async def _do_open(conv: str, url: str, emit: Optional[Emit]) -> Dict[str, Any]:
    from backend.vision.browser_session import BrowserSession, SessionBounds

    entry = _touch(conv, emit)
    if entry is not None and (not entry.session.available() or entry.session._budget_error()):
        await _RT.close_entry(conv, "replaced")  # dead or out of budget: start fresh
        entry = None

    # `source: "browser"` tells the panel this is the live browser, not a web
    # search: a search's sources, pages and summary must not be reset or
    # overwritten by it (the two paths shared one crawl state).
    _emit(emit, "CRAWLER_STARTED", {"query": url, "url_count": 1, "source": "browser",
                                    "job_id": entry.session._job_id if entry is not None else ""})
    if entry is not None:
        res = await entry.session.navigate_to(url, emit)
        if not res["ok"]:
            return _fail(res["error"])
        session = entry.session
    else:
        while len(_RT.sessions) >= _MAX_SESSIONS:  # bounded: the least recently used goes
            await _RT.close_entry(next(iter(_RT.sessions)), "evicted")
        session = BrowserSession(
            job_id=f"browser-{uuid.uuid4().hex[:12]}", url=url,
            goal="interactive browsing for the agent",
            bounds=SessionBounds(
                max_actions=_SESSION_MAX_ACTIONS, max_wall_ms=_SESSION_MAX_WALL_MS,
            ),
        )
        try:
            await session.open()
        except Exception as exc:  # noqa: BLE001 â€” open() released what it held
            await session.close()
            return _fail(f"browser unavailable: {str(exc)[:200]}")
        if not session.available():
            await session.close()
            return _fail("browser unavailable: the browser could not be started")
        _RT.sessions[conv] = _Entry(session=session, emit=emit)
        _emit(emit, "OPEN_TAB", {
            "tab_type": "web", "id": "live-reading", "title": url, "url": url,
            "job_id": session._job_id,
        })
        await session._announce_page(emit, force=True)

    # The panel shows the agent's real page live, beside the saved copies.
    # Idempotent: an open stream on the same page is kept.
    await session.start_live_view()
    if _PANEL_SIZE:
        await session.fit_viewport_to_panel(_PANEL_SIZE["width"], _PANEL_SIZE["height"])
    state = await session._page_state()
    return {
        "success": True,
        "content": (
            f'Opened {state["url"]} - "{state["title"]}". '
            f"Call browser_observe to see what you can click or type into."
        ),
        "url": state["url"], "title": state["title"], "job_id": session._job_id,
        "trust": "untrusted",
    }


def _need_session(conv: str, emit: Optional[Emit]) -> "tuple[Optional[_Entry], str]":
    entry = _touch(conv, emit)
    if entry is None or not entry.session.available():
        return None, "no open browser for this conversation; call browser_open(url) first"
    return entry, ""


async def _do_observe(conv: str, want_image: bool, emit: Optional[Emit]) -> Dict[str, Any]:
    entry, problem = _need_session(conv, emit)
    if entry is None:
        return _fail(problem)
    # The panel's shape before the marks are taken (a resize after them would
    # move every box). A no-op when the page already has it.
    if _PANEL_SIZE:
        await entry.session.fit_viewport_to_panel(_PANEL_SIZE["width"], _PANEL_SIZE["height"])
    res = await entry.session.observe(marked_screenshot=want_image, emit=emit)
    if not res["ok"]:
        return _fail(res["error"])
    marks = res["marks"]
    lines = [f'[{m["id"]}] {_label(m)}' + (" (disabled)" if m.get("disabled") else "")
             + ("" if m.get("in_view") else " (off screen)") for m in marks]
    content = (
        f'Page: "{res["title"]}" - {res["url"]}\n'
        f'Text: {res["digest"]}\n'
        f"Elements (pass the number as element_id to browser_act):\n"
        + ("\n".join(lines) if lines else "(none found)")
    )
    out: Dict[str, Any] = {
        "success": True, "content": content, "url": res["url"], "title": res["title"],
        "marks": marks, "marks_seq": res["marks_seq"], "trust": "untrusted",
    }
    image = res.get("marked_image")
    if image:
        b64 = base64.b64encode(image).decode("ascii")
        if len(b64) <= _MAX_IMAGE_B64:
            out["marked_screenshot"] = {"mime": "image/jpeg", "b64": b64}
    return out


async def _do_read(conv: str, max_chars: Any, emit: Optional[Emit]) -> Dict[str, Any]:
    entry, problem = _need_session(conv, emit)
    if entry is None:
        return _fail(problem)
    page = getattr(entry.session, "_page", None)
    if page is None:
        return _fail("no open browser for this conversation; call browser_open(url) first")
    try:
        cap = int(max_chars)
    except (TypeError, ValueError):
        cap = _READ_MAX_CHARS
    cap = max(1, min(cap, _READ_MAX_CHARS))
    text = str(await page.evaluate(_MAIN_TEXT_JS) or "").strip()
    truncated = len(text) > cap
    text = text[:cap]
    links = [(str(h), str(t)) for h, t in await page.evaluate(_LINKS_JS)]
    url = str(getattr(page, "url", "") or entry.session.url)
    title = str(await page.title() or "")
    content = (
        f'Page: "{title}" - {url}\nText: {text}'
        + ("\n(text cut at max_chars)" if truncated else "")
        + "\nLinks:\n" + ("\n".join(f"- {t} -> {h}" if t else f"- {h}" for h, t in links)
                          if links else "(none found)")
    )
    return {
        "success": True, "content": content, "text": text, "truncated": truncated,
        "links": [{"href": h, "text": t} for h, t in links],
        "url": url, "title": title, "trust": "untrusted",
    }


async def _gate_action(entry: _Entry, action: str, mark: dict, text: Optional[str]) -> Optional[Dict[str, Any]]:
    """The click-safety gate for one element action: ``None`` = go ahead, else the
    refusal result (``ok=false, pivot=true``). No input is dispatched on a refusal.

    safe -> act; unsafe -> refuse; unsure -> ask the user (bounded); a timeout or
    a "no" refuses. Refused elements are remembered for the rest of the task.
    One shadow row per assessment, off this path.
    """
    session = entry.session
    ctx = click_safety.ACT_CONTEXT.get() or {}
    page_url = str(getattr(getattr(session, "_page", None), "url", "") or getattr(session, "url", "") or "")
    key = click_safety.mark_key(mark, page_url)
    what = click_safety.describe(action, mark, page_url, text)
    if key in entry.refused:
        return click_safety.refusal(f"{what} was already refused in this task", "refused")

    verdict, reason = await click_safety.assess(ctx.get("goal") or "", action, mark, page_url, text)
    try:
        # REQ-5 (AC5.2/AC5.3): the click_safety shadow's state gains the
        # SESSION-SCOPED screenshot - the picture of the page this verdict is
        # about (never the desktop capture, and pinned NOW because the shadow
        # lane runs later, after the page may have moved). A capture failure
        # costs the row its image, never the gate.
        _shot = await session.screenshot()
    except Exception as exc:  # noqa: BLE001
        logger.debug("[browser_tools] click_safety screenshot skipped: %s", exc)
        _shot = None
    from backend.agent import click_safety_shadow
    # REQ-6 AC6.2/AC6.6 (Wave 5): REFUSE-DIRECTION sampling - on a bounded,
    # deterministic share of incumbent-SAFE verdicts the engine is asked
    # INLINE; it may only ever TIGHTEN (unsafe/unsure re-routes to the ask
    # below), never loosen. That consult's row is deferred and labelled by the
    # turn outcome, never by parity - so it replaces the parity submit, not
    # adds to it.
    _sampled = False
    if verdict == click_safety.SAFE:
        try:
            from backend.agent.decision_engine import (
                register_turn_pending,
                sampled_consult_ok,
                sampled_row,
                scope_now,
            )

            _scope_for_sample = scope_now()
            _sampled = sampled_consult_ok(
                "click_safety",
                "|".join((_scope_for_sample.get("turn_id", ""),
                          str(mark.get("role") or ""), what[:80])))
            if _sampled:
                _row = await asyncio.to_thread(
                    click_safety_shadow.record_assessment,
                    click_safety_shadow.statement(what, ctx.get("goal") or ""),
                    verdict, _shot, _scope_for_sample, True,
                )
                if _row is not None:
                    register_turn_pending(_scope_for_sample, sampled_row(
                        "click_safety", _row["chosen"], _row["confidence"],
                        engine_latency_ms=_row.get("engine_latency_ms"),
                        # its own cohort (2026-11-10), apart from the parity rows
                        criteria_version="click_safety/outcome-v1",
                        # the statement the model read (the screenshot is not
                        # stored): replayable text (oracle.md 12, 2026-11-09)
                        state={"goal": click_safety_shadow.statement(
                            what, ctx.get("goal") or "")}))
                    if _row.get("chosen") in ("unsafe", "unsure"):
                        verdict = click_safety.UNSURE  # falls through to ask
        except Exception as exc:  # noqa: BLE001 - a shadow never blocks
            logger.debug("[browser_tools] sampled refuse check skipped: %s", exc)
    if not _sampled:
        try:
            click_safety_shadow.submit_assessment(
                click_safety_shadow.statement(what, ctx.get("goal") or ""), verdict, _shot)
        except Exception as exc:  # noqa: BLE001 - the shadow never blocks an action
            logger.debug("[browser_tools] click_safety shadow skipped: %s", exc)
    if verdict == click_safety.SAFE:
        return None
    # Taxonomy SAFETY: the verdict becomes an event (no element text: it is untrusted).
    # The rules' reason names the element's label, so only the action and role are kept.
    _facts = {"action": action, "role": str(mark.get("role") or "")}
    if verdict == click_safety.UNSAFE:
        click_safety.emit_event(ctx, "UNSAFE_REFUSED", evidence="verifier", payload=_facts)
        entry.refused.append(key)
        return click_safety.refusal(f"{what} is not allowed: {reason}", verdict)
    click_safety.emit_event(ctx, "ESCALATED_UNSURE", payload=_facts)
    question = (
        f"IRIS wants to {what}. Task: {(ctx.get('goal') or 'browse')[:160]}. "
        f"Why I ask: {reason}. Allow it?"
    )
    if await click_safety.escalate(question, ctx):
        return None
    entry.refused.append(key)
    return click_safety.refusal(f"the user did not approve: {what}", verdict)


_MAX_LISTED_MARKS = 40


async def _mark_by_name(session: Any, want: str, emit: Optional[Emit]) -> "tuple[Any, str]":
    """(element id, "") for the ONE element whose visible name is ``want``, else
    (None, why + the numbered elements). Exact name first, then a unique substring.

    Live 2026-11-30 (eval b05, conv-11820): the model sent three clicks in one
    answer, before any observe, naming the link as text= / target= / link_text=
    "Library reference"; each failed "needs an element_id", the three failures
    spent browser_act's failure budget, and the task failed. A named target is
    resolved on a FRESH observe; an ambiguous or missing name is never guessed.
    """
    res = await session.observe(marked_screenshot=False, emit=emit)
    if not res.get("ok"):
        return None, str(res.get("error") or "could not observe the page")
    marks = res.get("marks") or []
    w = want.strip().lower()
    exact = [m for m in marks if w and str(m.get("name") or "").strip().lower() == w]
    hits = exact or [m for m in marks if w and w in str(m.get("name") or "").lower()]
    if len(hits) == 1:
        return hits[0].get("id"), ""
    lines = [f'[{m["id"]}] {_label(m)}' for m in marks[:_MAX_LISTED_MARKS]]
    why = ("no element was named" if not w
           else f"{len(hits)} elements are named {want!r}" if hits
           else f"no element is named {want!r}")
    listing = "\n".join(lines) or "(none found)"
    return None, (f"click needs an element_id: {why}. Elements (pass the number as "
                  f"element_id to browser_act):\n{listing}")


async def _do_act(
    conv: str, action: str, element_id: Any, text: Optional[str], emit: Optional[Emit],
    name: Optional[str] = None,
) -> Dict[str, Any]:
    entry, problem = _need_session(conv, emit)
    if entry is None:
        return _fail(problem)
    session = entry.session
    want = (name or (text if action == "click" else "") or "").strip()
    # Any click without an element_id (a name, a CSS selector, nothing) gets the
    # numbered elements back, so the next answer can pick one (live 2026-11-30:
    # selector= "a:has-text('Downloads')" failed with no list to choose from).
    if action == "click" and element_id is None:
        element_id, why = await _mark_by_name(session, want, emit)
        if element_id is None:
            return _fail(why)
    mark = None
    try:
        mark = next((m for m in session.last_marks if m.get("id") == int(element_id)), None)
    except (TypeError, ValueError):
        pass
    target = _label(mark)
    # An unknown element id never reaches the gate: interact() reports the stale id
    # itself, before any input or cursor event.
    if mark is not None:
        blocked = await _gate_action(entry, action, mark, text)
        if blocked is not None:
            # Taxonomy CONTROL: a refused element means the agent reaches the goal another
            # way (trigger = the NodeOutcome Reason of a policy refusal).
            click_safety.emit_event(
                click_safety.ACT_CONTEXT.get(), "PIVOT", evidence="verifier",
                trigger=click_safety.PIVOT_TRIGGER, action_signature=f"browser_act:{action}",
                payload={"verdict": blocked.get("verdict"), "action": action},
            )
            return blocked
    res = await session.interact(action, element_id, text, emit)
    if not res["ok"]:
        return _fail(res["error"])
    tail = (
        "The page changed; call browser_observe again to renumber the elements."
        if res["changed"] else "The page did not change."
    )
    return {
        "success": True,
        "content": (
            f'{res["action"]}{" " + target if target else ""} done. '
            f'Page: "{res["title"]}" - {res["url"]}. {tail}'
        ),
        "url": res["url"], "title": res["title"], "changed": res["changed"],
        "marks_seq": res["marks_seq"], "trust": "untrusted",
    }


def _best_passage(text: str, goal: str) -> str:
    """The paragraph of ``text`` that shares the most goal words (the first one when
    none does), at most ``_EXPLORE_PASSAGE_CHARS`` long."""
    from backend.crawler.cite import _tok
    from backend.crawler.site_links import goal_tokens

    want = goal_tokens(goal)
    chunks = [c.strip() for c in (text or "").split("\n") if len(c.strip()) >= 40]
    if not chunks:
        return (text or "").strip()[:_EXPLORE_PASSAGE_CHARS]
    best = max(chunks, key=lambda c: len(want & _tok(c)))
    return best[:_EXPLORE_PASSAGE_CHARS]


async def _read_related_page(context: Any, url: str, goal: str, budget_s: float) -> Dict[str, Any]:
    """Open ``url`` in a throwaway tab of the session's context, read it, close it."""
    from backend.vision.browser_pool import block_heavy_resources

    page = await context.new_page()
    try:
        await block_heavy_resources(page)
        await page.goto(url, wait_until="domcontentloaded",
                        timeout=int(min(_EXPLORE_NAV_MS, max(1.0, budget_s) * 1000)))
        title = (await page.title() or "").strip()[:120]
        text = await page.evaluate(_MAIN_TEXT_JS)
        return {"url": str(page.url or url), "title": title, "passage": _best_passage(text, goal)}
    finally:
        try:
            await page.close()
        except Exception:  # noqa: BLE001 - a leaked tab is closed with its context
            pass


async def _do_explore(conv: str, goal: str, max_pages: int, emit: Optional[Emit]) -> Dict[str, Any]:
    """Visit the goal-relevant same-site links of the session's current page, one
    background tab at a time, within ``_EXPLORE_TIMEOUT_S``. Reads only."""
    from backend.crawler.site_links import rank_same_site

    entry, problem = _need_session(conv, emit)
    if entry is None:
        return _fail(problem)
    session = entry.session
    page, context = getattr(session, "_page", None), getattr(session, "_context", None)
    if page is None or context is None:
        return _fail("no open browser for this conversation; call browser_open(url) first")
    base = str(getattr(page, "url", "") or session.url)
    links = [(str(h), str(t)) for h, t in await page.evaluate(_LINKS_JS)]
    targets = rank_same_site(links, base, goal, limit=max_pages)
    deadline = time.monotonic() + _EXPLORE_TIMEOUT_S
    visited: list = []
    for url in targets:
        left = deadline - time.monotonic()
        if left < 1.0:
            break  # the time bound holds: what is read so far is returned
        if await _egress_error(url):
            continue
        try:
            visited.append(await _read_related_page(context, url, goal, left))
        except Exception as exc:  # noqa: BLE001 - one bad page does not stop the rest
            logger.debug("[browser_tools] explore %s failed conv=%s: %s", url, conv, exc)
    try:
        session._renew_lease()
    except Exception:  # noqa: BLE001
        pass
    if not visited:
        body = "No other page of this site that matches the goal could be read."
    else:
        body = f'Read {len(visited)} related page(s) of {base} for "{goal}":\n' + "\n".join(
            f'[{i}] {p["url"]} - "{p["title"]}"\n    {p["passage"]}' for i, p in enumerate(visited, 1)
        )
    return {
        "success": True, "content": body, "pages": visited,
        "skipped": len(targets) - len(visited), "url": base, "trust": "untrusted",
    }
