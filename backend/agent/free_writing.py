"""Programs a model writes as plain text (workspace films and pictures).

MEASURED 2026-12-16: asked to put a drawing program inside a JSON tool argument, the local model wrote a
tiny first version in 16 s and then patched it (iris-574). Asked for plain text it wrote for more than
200 s, and its picture was better. So the model writes the program in a code block; IRIS places it, draws
it and shows it. The tools stay for everything around the program.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

PROGRAM_MIN_CHARS = 300
WRITING_TOKENS = 12_000         # what the same models used when asked with no tools

_FENCE_RE = re.compile(r"```[ \t]*([\w+-]*)[ \t]*\r?\n(.*?)(?:\r?\n[ \t]*```|\Z)", re.S)
_LANGS = {"", "js", "javascript", "mjs", "jsx", "ts"}
_SIZE_RE = re.compile(r"\b(\d{3,4})\s*(?:x|×|by)\s*(\d{3,4})\b", re.I)
_ASPECT_RE = re.compile(r"\b(?:16:9|9:16|1:1)\b")
_VERTICAL_RE = re.compile(r"\b(?:vertical|portrait|tiktok|shorts|youtube short|(?:instagram|ig) story)\b", re.I)
_SQUARE_RE = re.compile(r"\bsquare\b", re.I)
# The request points at something that is already there: the step looks at it before it writes.
NAMES_MATERIAL_RE = re.compile(
    r"(?i)\b(?:obj:|media:|references?|logo|attached|uploaded|existing|from my|like my|using my|with my|"
    r"use (?:the|my|this|these)|based on)")


def program_in(text: Optional[str], *, page: bool = False) -> Tuple[str, str, bool]:
    """(the program, the text around it, whether the answer ended before the program did)."""
    best = None
    for m in _FENCE_RE.finditer(text or ""):
        lang, body = m.group(1).lower(), m.group(2)
        matches = (lang in ("html", "") and "<html" in body.lower() if page
                   else lang in _LANGS and "iris." in body)
        if matches and (best is None or len(body) > len(best.group(2))):
            best = m
    if best is None or len(best.group(2)) < PROGRAM_MIN_CHARS:
        return "", text or "", False
    body = best.group(2).strip()
    closed = best.group(0).rstrip().endswith("```")
    # Some models forget the closing fence; a program whose braces all close is whole.
    cut = "</html>" not in body.lower() if page else not closed and body.count("{") != body.count("}")
    return body, (text[:best.start()] + text[best.end():]).strip(), cut


def frame_of(request: Optional[str], default: str = "landscape") -> str:
    """The frame the request names: WxH, vertical, square, or the default."""
    request = request or ""
    m = _SIZE_RE.search(request)
    if m:
        return f"{m.group(1)}x{m.group(2)}"
    # A stated ratio takes precedence over the subject or platform (iris-610).
    ratio = _ASPECT_RE.search(request)
    if ratio:
        return {"16:9": "landscape", "9:16": "vertical", "1:1": "square"}[ratio[0]]
    if _VERTICAL_RE.search(request):
        return "vertical"
    return "square" if _SQUARE_RE.search(request) else default


_SECONDS_RE = re.compile(r"(?i)\b(\d{1,3})[\s-]*(?:s|sec|secs|seconds?)\b")


def film_seconds(request: Optional[str], default: int = 10) -> int:
    """The length the request names."""
    return max([int(n) for n in _SECONDS_RE.findall(request or "")] or [default])


_SILENT_RE = re.compile(r"(?i)\b(?:no|without(?: any)?)\s+(?:music|sound|audio|voice(?:[- ]?over)?|narration)"
                        r"(?:\s+(?:or|and)\s+\w+)?\b|\bsilent\b")
_MUSIC_RE = re.compile(r"(?i)\b(?:music|song|track|soundtrack|beats?|drop|score)\b")


def wants_music(request: Optional[str]) -> bool:
    """The request asks for music ("with music", "cut it to my track"), not only says there is none."""
    return bool(_MUSIC_RE.search(_SILENT_RE.sub(" ", request or "")))


def title_of(request: Optional[str], fallback: str) -> str:
    """The name the request gives the piece ("Call the plate X", "for X, a ...")."""
    m = (re.search(r'(?i)\bcall(?:ed)?\s+(?:the\s+\w+\s+|it\s+)?["“]?'
                   r"""([A-Z][\w' -]{1,50}?)["”]?(?=\s+and\b|[.,;:]|$)""", request or "")
         or re.search(r"\bfor\s+([A-Z][\w' -]{1,50}?)(?=[.,;:]|\s+on\s+the\b|$)", request or ""))
    return m.group(1).strip() if m else fallback
