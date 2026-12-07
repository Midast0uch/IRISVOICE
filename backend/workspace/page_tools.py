"""The agent's page plate tools (workspace hub T8.3, REQ-25 AC2, D28).

  page_edit   DOM-aware edits on a page plate's HTML: select by CSS selector, change text,
              attributes, styles and classes, insert / replace / remove elements, add CSS
              rules - each call a version the user can undo
  page_check  open the page at phone, tablet and desktop sizes in the headless browser:
              screenshots, script errors, horizontal overflow, and basic accessibility
              (images without alt, empty links and buttons, heading order, missing lang/title)

Edits are parsed with BeautifulSoup (installed), never by string search, so "change the
second button's text" touches exactly that element.
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

from backend.workspace import board_tools as bt
from backend.workspace.board_service import BoardError, get_board_service

logger = logging.getLogger(__name__)

VIEWPORTS = {"phone": (390, 844), "tablet": (820, 1180), "desktop": (1440, 900)}
EDIT_OPS = ("set_text", "set_html", "set_attr", "remove_attr", "set_style", "add_class", "remove_class",
            "insert", "replace", "remove", "add_css", "set_title")
POSITIONS = ("append", "prepend", "before", "after")


def _err(msg: str, **extra: Any) -> Dict[str, Any]:
    return {"ok": False, "error": msg, **extra}


def _load(ctx, oid: str):
    data = get_board_service().read(ctx.project_id)
    obj = next((o for o in data["objects"] if o["id"] == oid), None)
    if obj is None or obj["kind"] != "page":
        raise BoardError(f"no page plate {bt._addr(oid)}")
    return obj, (data["heads"].get(oid) or {}).get("body") or ""


def _apply(soup, e: Dict[str, Any]) -> int:
    """One edit; returns how many elements it touched."""
    from bs4 import BeautifulSoup

    op = str(e.get("op") or "")
    if op not in EDIT_OPS:
        raise BoardError(f"op is one of {list(EDIT_OPS)}")
    if op == "add_css":
        head = soup.head or soup.new_tag("head")
        if not soup.head:
            (soup.html or soup).insert(0, head)
        st = soup.new_tag("style")
        st.string = str(e.get("css") or "")
        head.append(st)
        return 1
    if op == "set_title":
        head = soup.head or soup.new_tag("head")
        if not soup.head:
            (soup.html or soup).insert(0, head)
        (head.title or head.append(soup.new_tag("title")) or head.title).string = str(e.get("text") or "")
        return 1
    sel = str(e.get("selector") or "").strip()
    if not sel:
        raise BoardError(f"{op} needs a selector")
    found = soup.select(sel)
    if e.get("index") is not None:
        i = int(e["index"])
        found = found[i:i + 1] if -len(found) <= i < len(found) else []
    if not found:
        raise BoardError(f"no element matches {sel!r}")
    for el in found:
        if op == "set_text":
            el.string = str(e.get("text") or "")
        elif op == "set_html":
            el.clear()
            for c in list(BeautifulSoup(str(e.get("html") or ""), "html.parser").contents):
                el.append(c)
        elif op == "set_attr":
            for k, v in (e.get("attrs") or {}).items():
                el[str(k)] = str(v)
        elif op == "remove_attr":
            for k in e.get("names") or []:
                el.attrs.pop(str(k), None)
        elif op == "set_style":
            cur = dict(p.split(":", 1) for p in (el.get("style") or "").split(";") if ":" in p)
            cur = {k.strip(): v.strip() for k, v in cur.items()}
            cur.update({str(k): str(v) for k, v in (e.get("style") or {}).items()})
            el["style"] = "; ".join(f"{k}: {v}" for k, v in cur.items() if v != "")
        elif op in ("add_class", "remove_class"):
            cls = list(el.get("class") or [])
            for c in str(e.get("class") or "").split():
                if op == "add_class" and c not in cls:
                    cls.append(c)
                elif op == "remove_class" and c in cls:
                    cls.remove(c)
            el["class"] = cls
        elif op == "insert":
            where = str(e.get("position") or "append")
            if where not in POSITIONS:
                raise BoardError(f"position is one of {list(POSITIONS)}")
            frag = list(BeautifulSoup(str(e.get("html") or ""), "html.parser").contents)
            if where == "append":
                for c in frag:
                    el.append(c)
            elif where == "prepend":
                for c in reversed(frag):
                    el.insert(0, c)
            elif where == "before":
                for c in frag:
                    el.insert_before(c)
            else:
                for c in reversed(frag):
                    el.insert_after(c)
        elif op == "replace":
            frag = list(BeautifulSoup(str(e.get("html") or ""), "html.parser").contents)
            for c in frag:
                el.insert_before(c)
            el.decompose()
        elif op == "remove":
            el.decompose()
    return len(found)


def page_edit(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from bs4 import BeautifulSoup

    svc = get_board_service()
    oid = bt._oid(params.get("object_id"), ctx)
    try:
        obj, html = _load(ctx, oid)
    except BoardError as exc:
        return _err(str(exc))
    soup = BeautifulSoup(html or "<!doctype html><html><head></head><body></body></html>", "html.parser")
    edits = params.get("edits") if isinstance(params.get("edits"), list) else [params]
    touched = []
    for i, e in enumerate(edits):
        try:
            touched.append(_apply(soup, e))
        except (BoardError, ValueError, TypeError) as exc:
            return _err(f"edits[{i}]: {exc} (nothing saved)")
        except Exception as exc:  # noqa: BLE001 - a bad selector from soupsieve
            return _err(f"edits[{i}]: {type(exc).__name__}: {exc} (nothing saved)")
    res = svc.upsert(ctx.project_id, object_id=oid, kind="page", title=obj["title"], body=str(soup),
                     base_version=params.get("base_version"), by="agent", group=ctx.turn_id)
    return {"ok": True, "address": bt._addr(oid), "version": res["version"], "touched": touched,
            "branched": res["branched"], "next": "page_check to see it at phone, tablet and desktop"}


_A11Y_JS = r"""() => {
  const out = [];
  document.querySelectorAll('img').forEach(i => { if (!i.hasAttribute('alt')) out.push('image without alt: ' + (i.src||'').slice(0,60)) });
  document.querySelectorAll('a,button').forEach(b => { if (!(b.innerText||'').trim() && !b.getAttribute('aria-label')) out.push(b.tagName.toLowerCase() + ' without text or aria-label') });
  let last = 0; document.querySelectorAll('h1,h2,h3,h4,h5,h6').forEach(h => { const n = +h.tagName[1]; if (last && n > last + 1) out.push('heading jumps from h'+last+' to h'+n); last = n });
  if (!document.documentElement.lang) out.push('html has no lang');
  if (!document.title) out.push('page has no title');
  const over = document.documentElement.scrollWidth > window.innerWidth + 1;
  return {issues: out.slice(0, 30), overflow_x: over, height: document.documentElement.scrollHeight};
}"""


def page_check(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace import video_tools as vt
    from backend.workspace.media import chromium

    oid = bt._oid(params.get("object_id"), ctx)
    try:
        _, html = _load(ctx, oid)
    except BoardError as exc:
        return _err(str(exc))
    sizes = [s for s in (params.get("sizes") or list(VIEWPORTS)) if s in VIEWPORTS] or list(VIEWPORTS)
    out_dir = Path(tempfile.gettempdir()) / "iris_media"
    out_dir.mkdir(parents=True, exist_ok=True)

    async def run() -> List[Dict[str, Any]]:
        from playwright.async_api import async_playwright

        from backend.workspace.media.scenes import _fresh

        res = []
        async with async_playwright() as pw:
            br = await pw.chromium.launch(headless=True, **chromium.launch_kwargs(pw))
            try:
                for name in sizes:
                    w, h = VIEWPORTS[name]
                    pg = await br.new_page(viewport={"width": w, "height": h},
                                           device_scale_factor=2 if name == "phone" else 1)
                    errors: List[str] = []
                    pg.on("pageerror", lambda e, errors=errors: errors.append(str(e)[:200]))
                    pg.on("console", lambda m, errors=errors: errors.append(m.text[:200]) if m.type == "error" else None)
                    # the page runs as the board runs it: no network (the sandbox rule, C6)
                    await pg.route("**/*", lambda r: r.abort() if not r.request.url.startswith(("data:", "about:")) else r.continue_())
                    await _fresh(pg, html)
                    await asyncio.sleep(0.4)
                    shot = out_dir / f"page_{oid.replace(':', '_')}_{name}_{int(time.time())}.png"
                    await pg.screenshot(path=str(shot), full_page=bool(params.get("full_page", True)))
                    a11y = await pg.evaluate(_A11Y_JS)
                    res.append({"size": name, "viewport": [w, h], "image_path": str(shot), "errors": errors[:10], **a11y})
                    await pg.close()
            finally:
                await br.close()
        return res

    with vt._RENDER_SLOTS:
        views = asyncio.run(run())
    problems = []
    for v in views:
        if v["errors"]:
            problems.append(f"{v['size']}: {len(v['errors'])} script error(s)")
        if v["overflow_x"]:
            problems.append(f"{v['size']}: the page is wider than the screen (horizontal scroll)")
    issues = sorted({i for v in views for i in v["issues"]})
    return {"ok": True, "views": views, "problems": problems, "accessibility": issues,
            "note": "look at each image_path; fix problems with page_edit"}


HANDLERS = {"page_edit": page_edit, "page_check": page_check}
