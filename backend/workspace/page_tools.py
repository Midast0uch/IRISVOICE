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
    head = data["heads"].get(oid) or {}
    html = bt._text_head(ctx, head)
    if html is None and head.get("blob"):
        raise BoardError("Page source is not a text body. Open the attached file before editing.")
    return obj, html or ""


def _apply(soup, e: Dict[str, Any]) -> int:
    """One edit; returns how many elements it touched."""
    from bs4 import BeautifulSoup

    op = str(e.get("op") or "")
    if (op == "replace" and (not e.get("selector") or not isinstance(e.get("html"), str)
                             or not e["html"].strip())) or (op not in EDIT_OPS and ("old" in e or "new" in e)):
        raise BoardError("For an exact source change use board_update(object_id=..., base_version=..., "
                         "edits=[{'old': unique_source, 'new': replacement}]). "
                         "page_edit replace needs a CSS selector and non-empty html. Use remove for deletion.")
    if op in ("set_html", "insert") and not isinstance(e.get("html"), str):
        raise BoardError(f"{op} requires an html string")
    if op in ("set_text", "set_title") and e.get("text") is None:
        raise BoardError(f"{op} requires text")
    if op not in EDIT_OPS:
        raise BoardError(f"op is one of {list(EDIT_OPS)}")
    if op in ("set_attr", "set_style"):
        field = "attrs" if op == "set_attr" else "style"
        if not isinstance(e.get(field), dict) or not e[field]:
            raise BoardError(f"{op} requires a non-empty {field} object")
    if op == "remove_attr" and (not isinstance(e.get("names"), list) or not e["names"]
                                or not all(isinstance(k, str) and k.strip() for k in e["names"])):
        raise BoardError("remove_attr requires a list of attribute names")
    if op in ("add_class", "remove_class", "add_css"):
        field = "css" if op == "add_css" else "class"
        if not isinstance(e.get(field), str) or not e[field].strip():
            raise BoardError(f"{op} requires a non-empty {field} string")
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
        found = [found[i]] if -len(found) <= i < len(found) else []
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
    from soupsieve import SelectorSyntaxError

    svc = get_board_service()
    oid = bt._oid(params.get("object_id"), ctx)
    try:
        obj, html = _load(ctx, oid)
    except BoardError as exc:
        return _err(str(exc))
    soup = BeautifulSoup(html or "<!doctype html><html><head></head><body></body></html>", "html.parser")
    edits = params.get("edits", [params])
    if not isinstance(edits, list) or not edits:
        return _err("edits must be a non-empty list (nothing saved)", error_type="invalid_params")
    touched = []
    for i, e in enumerate(edits):
        try:
            if not isinstance(e, dict):
                raise BoardError("expected an edit object")
            touched.append(_apply(soup, e))
        except (BoardError, ValueError, TypeError, SelectorSyntaxError) as exc:
            return _err(f"edits[{i}]: {exc} (nothing saved)", error_type="invalid_params")
        except Exception as exc:  # noqa: BLE001 - preserve atomic failure on parser errors
            return _err(f"edits[{i}]: {type(exc).__name__}: {exc} (nothing saved)")
    res = svc.upsert(ctx.project_id, object_id=oid, kind="page", title=obj["title"], body=str(soup),
                     expected_head=params.get("_repair_head"),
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
  // WHAT is too wide (iris-516: "the page is wider than the screen" alone cost six guesses, 545 s,
  // and shrank a heading nobody asked about): elements that stick out of their parent and the screen.
  const wide = [];
  if (over) for (const e of document.body ? [document.body, ...document.body.querySelectorAll('*')] : []) {
    const r = e.getBoundingClientRect(), p = e.parentElement.getBoundingClientRect(), c = getComputedStyle(e);
    if (r.width < 1 || r.right <= innerWidth + 1 || r.right <= p.right + 1) continue;
    const pad = parseFloat(c.paddingLeft) + parseFloat(c.paddingRight), why = [];
    if (parseFloat(c.minWidth) > 0) why.push('min-width ' + c.minWidth);
    if (e.style.width) why.push('width ' + e.style.width);
    if (pad && c.boxSizing === 'content-box') why.push('plus ' + Math.round(pad) + 'px padding outside the width; box-sizing: border-box fits it and keeps the padding');
    if (c.whiteSpace.startsWith('nowrap') || c.whiteSpace === 'pre') why.push('white-space ' + c.whiteSpace);
    const id = e.id ? '#' + e.id : e.classList.length ? '.' + e.classList[0] : '';
    wide.push(e.tagName.toLowerCase() + id + ' is ' + Math.round(r.width) + 'px wide, ' + Math.round(r.right - innerWidth)
      + 'px past the ' + innerWidth + 'px screen' + (why.length ? ' (' + why.join(', ') + ')' : ''));
    if (wide.length >= 4) break;
  }
  return {issues: out.slice(0, 30), overflow_x: over, too_wide: wide, height: document.documentElement.scrollHeight};
}"""


def page_check(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace import video_tools as vt
    from backend.workspace.media import chromium

    oid = bt._oid(params.get("object_id"), ctx)
    try:
        obj, html = _load(ctx, oid)
    except BoardError as exc:
        return _err(str(exc))
    requested = params.get("sizes") or list(VIEWPORTS)
    if not isinstance(requested, list) or any(not isinstance(s, str) or s not in VIEWPORTS for s in requested):
        return _err("sizes must be a list of phone, tablet or desktop")
    sizes = list(dict.fromkeys(requested))
    click = params.get("click")
    observe = params.get("observe")
    expected = params.get("expected_text")
    if any(k in params for k in ("click", "observe", "expected_text")):
        fields = ("click", "observe", "expected_text") if "click" in params else (
            ("observe", "expected_text") if "expected_text" in params else ("observe",))
        for field in fields:
            value = params.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > 300:
                return _err(f"{field} must be a non-empty string of at most 300 characters. "
                            "Use observe for static text. A click requires observe and expected_text.",
                            error_type="invalid_params")
        if expected is not None:
            expected = expected.strip()
    out_dir = Path(tempfile.gettempdir()) / "iris_media"
    out_dir.mkdir(parents=True, exist_ok=True)

    async def run() -> List[Dict[str, Any]]:
        from playwright.async_api import Error as PlaywrightError, async_playwright, expect

        from backend.workspace.media.scenes import _fresh

        async with async_playwright() as pw:
            br = await pw.chromium.launch(headless=True, **chromium.launch_kwargs(pw))
            try:
                async def measure(name: str) -> Dict[str, Any]:
                    w, h = VIEWPORTS[name]
                    pg = await br.new_page(viewport={"width": w, "height": h}, accept_downloads=False,
                                           device_scale_factor=2 if name == "phone" else 1)
                    errors: List[str] = []
                    pg.on("pageerror", lambda e, errors=errors: len(errors) < 10 and errors.append(str(e)[:200]))
                    pg.on("console", lambda m, errors=errors: len(errors) < 10 and m.type == "error" and errors.append(m.text[:200]))
                    # the page runs as the board runs it: no network (the sandbox rule, C6)
                    await pg.context.route("**/*", lambda r: r.abort() if not r.request.url.startswith(("data:", "about:")) else r.continue_())
                    csp = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:">"""
                    await _fresh(pg, csp + html)
                    await asyncio.sleep(0.4)
                    interaction = {}
                    if click:
                        probe = {"click": click, "observe": observe, "expected": expected, "passed": False}
                        interaction["interaction"] = probe
                        try:
                            target = pg.locator("css=" + observe)
                            # Bounds on waits, not on the page: a working page returns at once. The
                            # phone view is the FIRST page of a fresh browser, and with the local
                            # model loaded only 400-800 MB RAM stays free: its first frames take
                            # seconds. MEASURED 2026-12-14 at 450 MB free on the iris-477 page with
                            # the old bounds: 2 of 6 checks failed phone only (inner_text 1 s, click
                            # 2.5 s timeouts) while desktop passed - the live iris-475/477 shape.
                            if await target.count() == 1 and await target.is_visible():
                                probe["before"] = (await target.inner_text(timeout=5000)).strip()[:300]
                            t0 = time.monotonic()
                            await pg.locator("css=" + click).click(timeout=10000)
                            await expect(target).to_have_text(expected, use_inner_text=True, timeout=5000)
                            probe["passed"] = await target.is_visible()
                            probe["ms"] = int((time.monotonic() - t0) * 1000)
                        except (PlaywrightError, AssertionError) as exc:
                            probe["error"] = str(exc)[:240]
                        try:
                            # After the click (a click may create the element): a selector that
                            # matches 0 or several elements cannot measure the claim at all -
                            # defects.py treats that as a faulty probe, not a faulty page.
                            probe["matches"] = await target.count()
                            if probe["matches"] == 1 and await target.is_visible():
                                after = " ".join((await target.inner_text(timeout=5000)).split())
                                probe["after"] = after[:300]
                                probe["passed"] = (probe["passed"] and after == " ".join(expected.split())
                                                   and after != " ".join(probe.get("before", "").split()))
                                if after == " ".join(probe.get("before", "").split()):
                                    probe.setdefault("error", "No visible text change. Check the action and observed selector.")
                            else:
                                probe["passed"] = False
                        except PlaywrightError as exc:
                            probe["passed"] = False
                            probe.setdefault("error", str(exc)[:240])
                    elif observe:
                        # Measure existing text without simulating a user action.
                        reading = {"observe": observe, "passed": False}
                        interaction["observation"] = reading
                        if expected is not None:
                            reading["expected"] = expected
                        try:
                            target = pg.locator("css=" + observe)
                            reading["matches"] = await target.count()
                            if reading["matches"] == 1 and await target.is_visible():
                                text = " ".join((await target.inner_text(timeout=5000)).split())
                                reading["text"] = text[:300]
                                reading["passed"] = bool(text) if expected is None else text == " ".join(expected.split())
                            else:
                                reading["error"] = "Need one visible match."
                        except PlaywrightError as exc:
                            reading["error"] = str(exc)[:200]
                    shot = out_dir / f"page_{oid.replace(':', '_')}_{name}_{time.time_ns()}.png"
                    try:
                        await pg.screenshot(path=str(shot), full_page=bool(params.get("full_page", True)))
                        picture = {"image_path": str(shot)}
                    except PlaywrightError as exc:
                        # Under the same memory pressure Chromium can fail to give a frame (live
                        # iris-478: "Unable to capture screenshot" crashed the whole check). The
                        # layout and click measurements stand without the picture.
                        logger.warning("[page_check] screenshot failed project=%s turn=%s object=%s size=%s: %s",
                                       ctx.project_id, ctx.turn_id, oid, name, str(exc)[:160])
                        picture = {"image_path": "", "image_error": str(exc)[:160]}
                    a11y = await pg.evaluate(_A11Y_JS)
                    result = {"size": name, "viewport": [w, h], **picture, "errors": errors[:10], **interaction, **a11y}
                    await pg.close()
                    return result

                # Each viewport already owns its browser context. Overlap the
                # independent waits, keeping request order and one render slot.
                if len(sizes) == 1:
                    return [await measure(sizes[0])]
                tasks = [asyncio.create_task(measure(name)) for name in sizes]
                try:
                    return await asyncio.gather(*tasks)
                finally:
                    for task in tasks:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                await br.close()

    with vt._RENDER_SLOTS:
        views = asyncio.run(run())
    problems = []
    for v in views:
        if params.get("capture") and v.get("image_path"):
            blob = get_board_service().put_blob(ctx.project_id, Path(v["image_path"]).read_bytes(), "image/png")
            media = vt._mname(blob["sha256"])
            if vt._index(ctx, media, "page_check", {"page": bt._addr(oid), "page_version": obj["head_version"],
                                                    "size": v["size"]}):
                v["output_ref"] = f"{bt._addr(oid)}@v{obj['head_version']}#{v['size']}:{media[6:]}"
        if click and not v["interaction"]["passed"]:
            problems.append(f"{v['size']}: click on {click} did not verify {observe}")
        if observe and not click and not v["observation"]["passed"]:
            problems.append(f"{v['size']}: visible text check failed for {observe}")
        if v["errors"]:
            problems.append(f"{v['size']}: {len(v['errors'])} script error(s)")
        if v["overflow_x"]:
            problems.append(f"{v['size']}: the page is wider than the screen (horizontal scroll)"
                            + (": " + "; ".join(v["too_wide"]) if v.get("too_wide") else ""))
    issues = sorted({i for v in views for i in v["issues"]})
    # A completed browser run can still have failed checks. Preserve that distinction
    # even when the model only sees the first part of the result.
    interactions = {v["size"]: v["interaction"]["passed"] for v in views} if click else {}
    readings = {v["size"]: v["observation"]["passed"] for v in views if "observation" in v}
    logger.info("[page_check] project=%s turn=%s object=%s version=%s interactions=%s problems=%d observations=%s",
                ctx.project_id, ctx.turn_id, oid, obj["head_version"], interactions, len(problems), readings)
    if click:
        # The probe's own record: a failed click without its arguments and error could not be
        # diagnosed (live iris-475/477 logged only phone=False).
        logger.info("[page_check] probe project=%s turn=%s click=%r observe=%r expected=%r %s",
                    ctx.project_id, ctx.turn_id, click, observe, expected,
                    "; ".join(f"{v['size']}: passed={v['interaction']['passed']} ms={v['interaction'].get('ms')} "
                              f"error={str(v['interaction'].get('error') or '')[:160]!r}" for v in views))
    # The measurement in words, first: a step result keeps only a 300-character head+tail
    # of a dict (node_executor._output_excerpt), so the per-size views were cut and a passed
    # check left "fit a phone without sideways scrolling" open (live iris-475: C=0.833).
    lines = []
    for v in views:
        wide = ": " + "; ".join(v["too_wide"][:2]) if v.get("too_wide") else ""
        parts = [f"wider than the screen (sideways scrolling){wide}" if v["overflow_x"] else "fits the width, no sideways scrolling",
                 f"{len(v['errors'])} script error(s)" if v["errors"] else "no script errors"]
        if click:
            parts.append(f"click on {click} showed \"{expected}\"" if v["interaction"]["passed"]
                         # the expected words only on a pass: a failed click is never evidence
                         else f"click on {click} did not show the expected text")
        elif observe:
            reading = v["observation"]
            parts.append(f"visible text at {observe}: {reading['text']!r}" if reading["passed"]
                         else f"visible text unverified at {observe}")
        lines.append(f"{v['size']}: " + ", ".join(parts))
    return {"output": "; ".join(lines), "ok": True, "version": obj["head_version"], "interactions": interactions,
            "problems": problems, "views": views, "accessibility": issues,
            "note": ("Check each interaction.passed and problems. Reopen the version after a repair."
                     if click else "Layout and static text. Check observation.passed and problems. No click was tested."
                     if observe else "Layout only. For behavior, read board_open body and run page_check with "
                     "click and observe CSS selectors and expected_text. Inspect images for appearance.")}


HANDLERS = {"page_edit": page_edit, "page_check": page_check}
