"""Node executor — one DER node runs as a bounded work loop (execution audit, Phase 2).

Owner decision (2026-10-01) supersedes the engine choice below: the loaded
TOOL MODEL (role tool_execution) runs node calls; the Brain only for vision.
The 2026-09-29 failure was a small model choosing ONE tool from a goal string;
here it runs the full loop with the request, earlier results and tool results.

Owner decision (2026-09-29): ONE engine. The DER-DAG stays the planner and
brancher; each node runs a bounded loop through ``run_node(goal, ctx)``, in
this module and not in agent_kernel.py. The old seam — "one node = one tool
call picked by the small tool model from a goal string" — is replaced here.

Why: eval re-runs on 2026-09-29 showed the 2.6B tool model resolving
"Fix the off-by-one error in mathutils.py" to read_file six times in a row;
the same task passed only in the run where it happened to pick edit_file.

Inside a node the Brain sees the goal, the earlier node results, and its own
tool calls with their results word for word. It calls tools natively (the
Brain is the pen: it writes file bodies itself). The node ends when the Brain
answers without a tool call, or when the node's time budget runs out — a round
count never ends it. A tool exception becomes a typed tool result the Brain can
react to. The Brain closes each node with `STATUS: done` or `STATUS: failed:
<reason>`; a failing last command is always stated in the step result, so the
verifier and the final answer see it. (An earlier rule failed every node whose
last command exited non-zero; that failed "run the tests to see the errors"
steps and DER retried them four times - coding eval c11/c14, 2026-09-29.)
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from backend.agent.free_writing import (NAMES_MATERIAL_RE, WRITING_TOKENS, film_seconds, frame_of, program_in, title_of)
from backend.agent.context_view import (
    ASSISTANT_ANSWER,
    ASSISTANT_TOOL_CALLS,
    HARNESS_NOTE,
    SCREENSHOT,
    STEP_GOAL,
    SYSTEM,
    TOOL_RESULT,
    Block,
    ContextView,
    PLACEHOLDER_MAX_CHARS,
    Ref,
    count_view_fallback,
    offload_decision,
    render_placeholder,
)
from backend.agent.context_gauge import estimate_tokens as _estimate_tokens
from backend.agent.inference.errors import EmptyModelResponseError, MalformedToolCallError

logger = logging.getLogger(__name__)

# The tool menu inside a node - ONE menu in both modes (owner 2026-10-01:
# developer mode differs only by self-modification; 2026-10-03: nodes are
# universal). The mode's capability filter (CapabilitySet.blocked_tools, in
# the tool bridge's list) still takes run_command and git out in personal
# mode; the web toggle alone adds or removes search and the browser.
NODE_TOOLS = (
    "read_file", "edit_file", "write_file", "grep_files", "glob_files",
    "list_directory", "create_directory", "run_command", "git_status", "git_diff",
    "read_command_output", "stop_command",
    # Live browser control (owner 2026-10-02: developer mode too). The base
    # tool list holds these only while the web toggle is ON - the one gate.
    "browser_open", "browser_observe", "browser_act", "browser_explore",
    # A picture of the page (the live one when no URL is given). It was missing
    # here: a planned "capture a screenshot" step could only click (live
    # 2026-10-12, the reply said the screenshot failed).
    "screenshot_page",
    # Web research (also web-toggle gated) and the user's own desktop.
    "search", "crawler_query",
    "open_url", "launch_app", "open_file", "get_system_info", "recall_memory",
    # `remember` is NOT here (2026-10-30, measured): the Oracle's
    # tool_choice could force it inside a step, and the step prompt's
    # "set step_done" instruction landed in its free-text args -
    # `fact:step_done` and `fact:STATUS: done` reached the live pin
    # store. A step does not learn durable user facts; the direct
    # path owns `remember`. `recall_memory` stays: a step may need a
    # fact the user taught earlier.
    # The one way a card appears (reply-surface audit, Phase A): a node that
    # made a report, a file or a page to keep hands it over with a title.
    "create_artifact",
    # custom MCP servers (2026-12-01, owner: "the agent access to create those"): list, call, add (add always asks)
    "mcp_list_servers", "mcp_call", "mcp_add_server", "mcp_search", "mcp_scaffold_server",
    # Graph expansion and schema reading (2026-12-07): any step may grow the plan from what
    # it learned (the node records it; the loop grafts it when the step settles), and read a
    # tool's parameters instead of probing them by error.
    "plan_expand", "tool_help",
)

# The screen family joins the menu only when the step's goal is about the
# screen (tool_decision._vision_relevant - the rule the decision box used),
# so a coding node is not offered clicks at screen coordinates.
NODE_SCREEN_TOOLS = (
    "take_screenshot", "vision_analyze_screen", "gui_click", "gui_type", "gui_press_key",
)

# The board and media family (workspace hub REQ-15/REQ-23) joins the menu when the
# step is about the whiteboard or a video - like the screen family above. Measured
# 2026-12-07 (promo gate run A): without it a step "Capture visual footage of the
# whiteboard workspace" had only file tools and searched the disk with run_python
# for "whiteboard data" nine times; the board tools existed but no step could call them.
NODE_BOARD_TOOLS = (
    "cad_generate", "cad_edit", "cad_inspect", "cad_export",
    "project_run", "project_stop", "project_ports", "preview_open", "preview_screenshot",
    "board_read", "board_find", "board_open", "board_add", "board_update", "board_remove",
    "board_layout", "board_task", "board_comments", "board_reply", "board_comment", "board_snapshot",
    "board_view", "board_film", "board_record",
    "video_graphic", "video_text", "video_card", "video_voice", "video_music", "video_sound",
    "video_import", "video_beats", "video_edit", "video_export", "video_inspect",
    "image_edit", "image_export", "page_edit", "page_check", "craft_guide", "board_verdict", "video_review",
    "board_blueprint", "scene_edit", "scene_render", "scene_export", "board_library",
)
# What counts as a step making progress (the sub-loop continuation, der/physics.py
# _split_step): calls that leave something behind - files, board changes, media. Not
# reads, searches or clicks.
NODE_PRODUCING_TOOLS = frozenset({
    "cad_generate", "cad_edit", "cad_export",
    "write_file", "edit_file", "create_directory", "create_artifact",
    "board_add", "board_update", "board_layout", "board_task", "board_reply", "board_comment",
    "board_film", "board_record", "board_view", "video_graphic", "video_text", "video_card", "video_voice",
    "video_music", "video_sound", "video_import", "video_edit", "video_export",
    "image_edit", "image_export", "page_edit", "board_blueprint", "scene_edit", "scene_render", "scene_export",
    "board_library",   # op=save adds a studio item (list/get only read - the stall window counts calls)
})
_BOARD_PREFIXES = (
    "project_run", "project_stop", "project_ports", "preview_", "localhost",
    "board", "whiteboard", "workspace", "plate", "obj:", "video", "promo", "film", "footage", "clip", "storyboard",
    "music", "soundtrack", "audio", "voiceover", "voice-over", "narrat", "trailer", "montage",
    "animat", "scene", "keyframe", "subtitle", "caption", "b-roll", "reel", "teaser", "motion",
    "poster", "banner", "thumbnail", "flyer", "mockup", "landing", "craft", "verdict",
    "3d", "render", "turntable", "rig", "illustrat", "heightmap", "displacement", "painting",
)


_NOT_BOARD = ("clipboard", "boarding", "motionless")


def producing_call(name, params):
    return name in NODE_PRODUCING_TOOLS and (params or {}).get("op") not in (
        "catalog", "read", "diff", "list", "get", "source", "preview", "storyboard")


def _code_call_produced(content: str, last: str) -> bool:
    """A code call is progress when it returns something NEW: a repeated identical result
    teaches nothing. 2026-12-09 (B21): the code-mode cap was a flat 6 calls, so a converging
    analysis was cut mid-work while a flailing one got all 6."""
    return bool((content or "").strip()) and content != last



def board_relevant(goal: str) -> bool:
    """A step about the whiteboard or a video (token prefixes, never substrings
    inside other words: 'keyboard' and 'clipboard' do not fire)."""
    toks = [t.strip(",.?!:;()[]\"'").lower() for t in (goal or "").split()]
    if ("server" in toks and {"dev", "project", "start", "stop", "run"}.intersection(toks)
            or "preview" in toks and {"project", "app", "port", "server", "html"}.intersection(toks)):
        return True
    return any(t.startswith(_BOARD_PREFIXES) and not t.startswith(_NOT_BOARD)
               for t in toks if t)


def board_repair_brief(task: str) -> str:
    """Keep a targeted correction on the existing artifact and its verification tools."""
    # A lead-in that names the artifact ("On my Night desk page, rename ...") still
    # opens a correction; the verb, not the word order, makes it a repair.
    if not re.match(r"(?i)^\s*(?:(?:on|in|inside|for|within)\s+(?:my|the|this|our)\b[^,.;]{0,80},\s*)?"
                    r"(?:(?:please|can you|could you|would you|help me)\s+)*"
                    r"(?:fix|repair|debug|correct|troubleshoot|diagnose|verify|check|change|adjust|recolou?r|"
                    r"tweak|retouch|edit|update|replace|rename|relabel|retitle|reword)\b", task or ""):
        return ""
    if not board_relevant(task) or not re.search(r"(?i)\b(?:whiteboard|board|plates?|workspace|reel|cut|timeline|render|design|animation|"
                     r"layers?|illustration|painting|poster|mix|composition|footage|promo)\b", task):
        return ""
    if re.search(r"(?i)\b(?:redesign|reimagine|rebrand|rebuild|"
                 r"(?:make|create|build|produce|design)\s+(?:a|an|another|new)\b)", task):
        return ""
    note = ("Existing Workspace artifact. Use the native tools for this step. "
            "Read board_read regions then board_open by address for the exact body and version. "
            "Keep a requested repair and its regression check together. A lookup cannot prove a repair. "
            "If edits are requested, change only the cause with base_version, then reopen and verify. "
            "Stop on a branch. Report any failed or unobserved check.")
    if re.search(r"(?i)\b(page|html|website|button|form|interaction)\b", task):
        note += (" For a page interaction, distinguish the trigger label from the resulting state. "
                 "Use a single edit-and-check step for a local defect. Use page_edit for DOM changes "
                 "or board_update(object_id=address, base_version=source['version'], "
                 "edits=[{'old': unique_source, 'new': replacement}]) for inline script. "
                 "After a write, check the saved result before trying another edit. "
                 "For clicks, run page_check with click and observe CSS selectors, expected_text and sizes. "
                 "Check each interaction.passed and problems against the saved version. No external browser is needed.")
    if re.search(r"(?i)\b(image|illustration|drawing|painting|layers?|poster|png)\b", task):
        note += (" For a layered picture use one edit-and-check step. Use board_read then board_open on "
                 "the existing design, not its render or a library example. For a whole-layer color change "
                 "use image_edit(op='layer_update', layer=name, effects={'hue': degrees}) keeping prior filters. "
                 "Hue is a relative rotation from the unfiltered layer, in degrees. Use the requested hue minus "
                 "the source hue, then check the actual exported color. "
                 "For procedural changes open code_source.code_plate, patch only the relevant JS with "
                 "board_update(object_id=code, base_version=v, edits=[{'old':old,'new':new}]), "
                 "then image_edit op=rebuild on the image. "
                 "Check output_bytes.changed and unchanged against the request, inspect source_pixels and "
                 "export that image with image_export. Compare export_pixels and actual appearance. "
                 "Do not recreate the design or flatten it.")
    return note


# Which board/media tools a step's code is told about (Workbench code mode lists only the
# tools a step names, <= 5). Measured 2026-12-07 (promo gate A6): no step named a media
# tool, so the code never learned tools.video_beats existed - it wrote its own beat
# tracker, needed librosa, hit the 512 MB worker cap and spent ~5 min of the turn.
_BOARD_NEED = (
    (("server", "localhost", "ports", "project_run", "project_stop"), ("project_ports", "project_run", "project_stop", "preview_open", "preview_screenshot")),
    (("preview",), ("preview_open", "preview_screenshot", "project_ports")),
    (("3d", "mesh", "terrain", "heightmap", "displacement", "relief", "turntable"),
     ("scene_edit", "scene_render", "board_library")),
    (("cad", "forge", "stl", "3mf", "through-hole"), ("cad_generate", "cad_edit", "cad_inspect", "cad_export")),
    (("glb", "gltf", "usdz", "stl"), ("scene_export",)),
    (("illustrat", "painting", "painted", "procedural", "texture", "drawing", "pigment"),
     ("image_edit", "image_export", "board_library", "board_add", "craft_guide")),
    (("library", "preset"), ("board_library",)),
    # the craft notebook first: style and quality words open it (D29)
    (("style", "look", "lens", "promo", "vlog", "podcast", "cinematic", "trailer", "apple", "google",
      "creative", "professional", "polish", "aesthetic", "brand", "music-video", "gaming"), ("craft_guide",)),
    (("beat", "bpm", "tempo", "rhythm", "music", "track", "song", "soundtrack"), ("video_import", "video_beats")),
    (("film", "footage", "capture", "b-roll", "clip", "shot"), ("board_film",)),
    (("record", "yourself", "working", "build", "demo", "live"), ("board_record",)),
    (("still", "screenshot", "picture", "image", "look"), ("board_view",)),
    (("edit", "cut", "assemble", "timeline", "sequence", "compose", "montage"), ("video_edit",)),
    (("export", "render", "deliver", "mp4", "file"), ("video_export", "video_inspect")),
    (("title", "card", "intro", "outro", "end"), ("video_card",)),
    (("text", "caption", "headline", "kinetic", "typography", "credit", "lower"), ("video_text",)),
    (("graphic", "animation", "motion", "logo", "chart", "overlay"), ("video_graphic",)),
    (("voice", "narrat", "voiceover", "voice-over"), ("video_voice",)),
    (("sound", "sfx", "whoosh", "effect"), ("video_sound",)),
    (("review", "critique", "polish", "improve", "refine", "quality", "iterate"), ("video_review",)),
    (("board", "whiteboard", "plate", "feature", "capabilit", "offer", "inventory"), ("board_read", "board_open")),
    (("poster", "banner", "thumbnail", "flyer", "cover", "design", "layout", "mockup", "social", "advert", "ads"),
     ("image_edit", "image_export")),
    (("page", "landing", "website", "site", "html", "responsive", "web"), ("board_open", "page_check", "page_edit")),
)


def plate_operations(plate, admitted):
    """Operations on this observed plate, never a permission or required sequence."""
    kind = plate.get("kind")
    if not isinstance(kind, str):
        return ()
    if plate.get("file"):
        # Exports share their program's kind but contain a blob, not a program.
        names = ("video_inspect",) if kind == "video" else ()
    else:
        names = {
            "page": ("page_edit", "page_check"),
            "image": ("image_edit", "image_export"),
            "model3d": ("scene_edit", "scene_render", "scene_export"),
            "cad": ("cad_inspect", "cad_edit", "cad_export"),
            "video": ("video_edit", "video_export"),
            "code": ("board_update",),
            "task": ("board_task",),
        }.get(kind, ())
    return tuple(n for n in names if n in admitted)


def board_tools_for_goal(goal: str, allowed, limit: int = 5) -> frozenset:
    """The board/media tools a step's code should know about, by the words of its goal."""
    toks = [t.strip(",.?!:;()[]\"'").lower() for t in (goal or "").split()]
    # Match the short noun exactly. Prefix matching also captured add and address.
    toks = ["advert" if t == "ad" else t for t in toks]
    picked: list = []
    if any(t.startswith(("image", "illustrat", "drawing", "painting", "layer", "poster")) for t in toks) and any(
        t.startswith(("edit", "repair", "fix", "patch", "rebuild", "update", "chang", "adjust", "recolor", "recolour",
                      "locate", "inspect", "existing", "read", "find", "open")) for t in toks
    ):
        picked.extend(n for n in ("board_open", "board_update", "image_edit", "image_export", "board_read")
                      if n in allowed)
    # A 3D scene plate: "scene" alone named no scene tool (only 3d/mesh/terrain/turntable did), so
    # the small-window menu cut dropped scene_edit and the step could not edit the scene (live
    # iris-498: "Add the text Open daily below the sign in my Night desk sign scene" got image and
    # board_view tools, failed four times on the stage). In a video goal "scene" means a shot.
    if any(t.startswith(("scene", "3d", "model3d")) for t in toks) and not any(
            t.startswith(("video", "promo", "reel", "film", "clip", "timeline", "trailer", "footage")) for t in toks):
        picked.extend(n for n in ("board_open", "scene_edit", "scene_render") if n in allowed and n not in picked)
    # Making a NEW board piece needs the board's own creation tools (live iris-471: the menu cut
    # dropped board_add for "Create a one-screen landing page", the step made a chat artifact
    # instead of a plate, and page_check found no page to check).
    _make = any(t.startswith(("creat", "make", "build", "design", "draft", "generat", "produc", "new"))
                for t in toks)
    if _make and any(t.startswith(("page", "website", "site", "landing", "html", "webpage")) for t in toks):
        picked.extend(n for n in ("board_add", "page_edit", "page_check", "board_open")
                      if n in allowed and n not in picked)
    elif _make and any(t.startswith(("poster", "image", "illustrat", "graphic", "banner", "thumbnail",
                                     "logo", "drawing", "picture")) for t in toks):
        picked.extend(n for n in ("image_edit", "image_export", "board_add", "board_open")
                      if n in allowed and n not in picked)
    # Putting something into an edit is a video_edit step (live iris-464: "add the Caption layer
    # ... as a shot in my Promo video" got craft_guide, board_film and video_text, not video_edit).
    if any(t.startswith(("video", "reel", "timeline", "promo")) for t in toks) and any(
        t.startswith(("add", "insert", "place", "put", "append", "use", "include", "link")) for t in toks
    ):
        picked.extend(n for n in ("video_edit", "board_open") if n in allowed and n not in picked)
    if any(t.startswith(("page", "website", "html", "button", "interaction")) for t in toks) and any(
        t.startswith(("edit", "repair", "fix", "patch", "correct", "update", "chang")) for t in toks
    ):
        picked.extend(n for n in ("board_open", "board_update", "page_check", "page_edit", "board_read")
                      if n in allowed)
    # Pair each verification with the plate revision it actually examined.
    # This only advertises callbacks already on the node menu.
    if any(t.startswith(("inspect", "verify", "check", "compare", "diagnos", "review", "audit")) for t in toks):
        for words, checks in (
            (("page", "website", "html", "button", "interaction", "responsive"), ("board_open", "page_check")),
            (("audio", "loudness", "lufs", "sound", "mix"), ("video_inspect", "board_open")),
            (("image", "design", "drawing", "layer", "graphic", "illustrat"), ("board_open", "board_read")),
        ):
            if any(t.startswith(words) for t in toks):
                picked += [n for n in checks if n in allowed and n not in picked]
    for words, tools in _BOARD_NEED:
        if any(t.startswith(words) for t in toks):
            picked += [n for n in tools if n in allowed and n not in picked]
    return frozenset(picked[:limit])


_SYSTEM = (
    "You are doing ONE step of a larger task. Files are in the project folder "
    "(written `.`). Use the tools to do the step, then answer with a short plain "
    "summary of what you did and what the result was — with no tool call.\n"
    "Rules:\n"
    "- Paths are relative to the project folder: `main.py`, `pkg/mod.py`.\n"
    "- Read a file before you change it.\n"
    # MEASURED 2026-11-06: a step whose goal named ONE file still did 9 calls
    # (read, list, glob, list again, git_status, run x3, recall_memory) - every
    # extra call is a full model round trip. Do the step, not a survey.
    "- Do only what the step names. Do NOT survey: do not list directories, "
    "check git status, or recall memory unless the step's goal explicitly "
    "asks for it. If the goal gives a file path, read THAT path directly - "
    "do not glob or list to find it. If the goal or expected output mentions "
    "the file's conventions or style, the file's own code IS the convention: "
    "read that file only, never config files or directory listings. Do not "
    "repeat a call you already made.\n"
    "- Create a file or folder only when the task asks for one; give findings "
    "in your answer, not in a file.\n"
    "- Change an existing file with edit_file: `old` must be copied exactly from "
    "the file and match once. Use write_file only for a new file or a full rewrite.\n"
    "- When the step is about behaviour, run the tests with run_command and read "
    "the result. A non-zero exit code means it failed.\n"
    "- Do only this step: later steps do the rest of the task. Stop as soon as "
    "this step's goal is met. Do not ask the user questions.\n"
    "End your final answer with one line: `STATUS: done` when the step's goal is "
    "met (a step that only has to OBSERVE failing tests is met once you saw "
    "them), or `STATUS: failed: <reason>` when it is not.\n"
    "When a tool call will finish the step, set its `step_done` argument to true "
    "and put a one-line summary of the step in `step_summary`: if every tool call "
    "in that answer succeeds, the step ends there and you are not asked again."
)

# Every node tool takes these two optional arguments (owner 2026-10-01). A
# model that sends tool calls leaves the text part empty (gemma via Ollama:
# 0 of 15 steps closed through a STATUS line in the tool answer), but it fills
# arguments, so the closing signal rides on the call. Removed before dispatch.
# _SYSTEM already explains both fields once. Repeating that explanation
# per function cost over 6,000 characters on the full board menu per call.
_CLOSE_ARGS = {"step_done": {"type": "boolean"}, "step_summary": {"type": "string"}}


# The least of each call's result a closing answer keeps (its head). The
# step's evidence window downstream (agent_kernel._step_evidence_cap) holds
# this much per call.
NODE_BLOCK_HEAD = 2500

# Tools whose result IS the step's payload (the data a reply is built from): a connection's answer, a search, a read.
# Mirrors the kernel's wide-evidence sets (_DER_GATHER_TOOLS / _DER_SEARCH_TOOLS / _DER_READ_TOOLS) plus mcp_call.
_DATA_TOOLS = frozenset({
    "mcp_call", "crawler_query", "web_search", "search", "fetch_url", "read_file", "browser_read",
    "grep_files", "glob_files", "get_rendered_documents", "get_document", "read_document",
    "get_rendered_document", "recall_research",
})

# A page with this few marked elements is one the element list cannot carry
# (canvas, images, charts): the vision model reads the screenshot instead.
_POOR_DOM_MARKS = 3
_SCREENSHOT_NOTE = (
    "The marked screenshot of the page: each numbered box is the element_id "
    "for browser_act."
)
_PICTURE_NOTE = (
    "The picture your last call made. Look at it as a viewer: is each thing the request names there, whole, "
    "recognisable and in its place? Fix the weakest thing, or finish."
)
_PICTURE_QUESTION = (
    "What is in this picture? Name each object, where it is, and its colour. Then name the worst fault you can "
    "see: an object that floats, is cut off, hidden, too dark, or does not look like what it should be. The "
    "request was: "
)
_NO_EYES = ("No model in this setup can look at this picture. Judge it from the measurements above and from the "
            "sizes and positions you chose. Do not write scripts that read pixels.")
_RENDER_TOOLS = frozenset({"image_export", "scene_render", "page_check", "board_view",
                           "video_graphic", "video_inspect", "video_export", "video_review", "video_edit"})
# A place or thing that a film waits for is taken as it is after this long. iris-582: DeepSeek polished one of five
# places for 56 minutes (10 to 18 minutes for the others) while the film stood still; nobody was there to say "enough".
MATERIAL_S = 600.0
_CORRECTIONS_MAX = 3    # corrected renders of a one-step picture or scene after its first
_LOOKS_MAX = 6          # looks by a second model in one step; each is a model call
_PICTURE_SIDE = 768     # the longest side sent to a model
_SHEET_SIDE = 1280      # of a sheet of frames: each frame must stay readable
_SHEET_TEXT = " It is a sheet of frames from ONE film, in time order, left to right, then down."
_OLD_SCREENSHOT = "[an earlier page screenshot was here; only the newest is kept]"


def _screenshot(raw: Any) -> str:
    """The JPEG base64 of a browser_observe result's marked screenshot, or ""."""
    if not isinstance(raw, dict):
        return ""
    shot = raw.get("marked_screenshot")
    return str(shot.get("b64") or "") if isinstance(shot, dict) else ""


def _made_picture(name: str, raw: Any) -> str:
    """The JPEG base64 of the picture a render tool just made, or "". A text-only step spent most of
    iris-535, 538 and 544 on pixel scripts: the result named `image_path` and nothing opened it."""
    data = raw.get("result") if isinstance(raw, dict) and isinstance(raw.get("result"), dict) else raw
    if name not in _RENDER_TOOLS or not isinstance(data, dict):
        return ""
    check = data.get("check") if isinstance(data.get("check"), dict) else {}
    sheet = data.get("contact_sheet") or check.get("contact_sheet") or data.get("storyboard")
    path = sheet or data.get("image_path")
    if not path and name == "page_check":
        path = next((v["image_path"] for v in data.get("views") or [] if v.get("image_path")), None)
    if not path:
        return ""
    side = _SHEET_SIDE if sheet else _PICTURE_SIDE
    try:
        import base64
        import io

        from PIL import Image

        with Image.open(path) as im:
            im.thumbnail((side, side))
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                flat = Image.new("RGB", im.size, "#808080")
                flat.paste(im, mask=im.getchannel("A"))
                im = flat
            out = io.BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=85)
        return base64.b64encode(out.getvalue()).decode("ascii")
    except Exception as exc:  # noqa: BLE001 - the measurements still stand
        logger.warning("[run_node] picture of %s unreadable path=%s: %r", name, path, exc)
        return ""


def _drop_old_screenshots(messages: List[Dict[str, Any]]) -> None:
    """Keep only the most recent batch in history: each costs ~1k tokens and an
    old page state only misleads."""
    for m in messages:
        if isinstance(m.get("content"), list) and any(
                isinstance(p, dict) and p.get("type") == "image_url" for p in m["content"]):
            m["content"] = _OLD_SCREENSHOT


def _discovery_menu(tools, focus, suggestion, omitted=()):
    """Project a schema view only. Dispatch still checks the original node menu."""
    families = {n.partition("_")[0] for n in focus}
    families.update(("board", "craft"))
    if len(families) == 2 and not omitted:
        return tools
    kept, deferred = [], list(omitted)
    help_index = None
    for tool in tools:
        name = tool["function"]["name"]
        if name == "tool_help":
            help_index = len(kept)
        if (len(families) > 2 and name in NODE_BOARD_TOOLS and name != suggestion
                and name.partition("_")[0] not in families):
            deferred.append(name)
        else:
            kept.append(tool)
    if help_index is None or not deferred:
        return tools
    help_tool = kept[help_index]
    fn = help_tool["function"]
    desc = (fn.get("description") or "") + " Load another tool by name: " + ", ".join(deferred)
    kept[help_index] = {**help_tool, "function": {**fn, "description": desc}}
    return kept


def _with_close_args(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for t in tools:
        fn = dict(t.get("function") or {})
        params = dict(fn.get("parameters") or {"type": "object"})
        params["properties"] = {**(params.get("properties") or {}), **_CLOSE_ARGS}
        fn["parameters"] = params
        out.append({**t, "function": fn})
    return out


@dataclass
class NodeContext:
    generate: Callable[..., tuple]            # router.generate(role, messages, tools=..., ...)
    execute: Callable[[str, dict], Any]       # dispatch one tool -> raw result
    format_result: Callable[[str, Any], str]  # (tool, raw) -> text for the model
    tools: List[Dict[str, Any]]               # OpenAI function schemas
    prior_results: List[Dict[str, Any]] = field(default_factory=list)
    # The user's request word for word. The step goal is the planner's
    # paraphrase and drops details (coding eval c10, 2026-09-29: the goal kept
    # "add, remove and count" but lost "qty <= 0 raises ValueError").
    task: str = ""
    workdir: str = ""
    budget_s: float = 300.0
    # A node is ONE step now (owner 2026-10-03), not the old composite of
    # steps the 300 s budget was sized for. Measured 2026-10-03 over 1,334
    # successful nodes in logs/iris.log: 93% made <= 5 tool calls, 99% <= 12.
    # Live the same day a browser node clicked through linked articles for
    # its whole 300 s (~22 calls). At this many calls the node closes and
    # reports whether its step is met; the DER decides what comes next.
    max_calls: int = 12
    # The progress window (owner 2026-12-08: "why a timed budget - progress towards the goal").
    # stall_calls: the node stops after this many calls without a successful PRODUCING call
    # (not a productive stop: no continuation). fold_at: when the node's context fills to this
    # share of ctx.window it hands over to a fresh continuation (a productive stop). With these
    # set, max_calls / budget_s are only the runaway backstop. 0 = off (the old fixed caps).
    stall_calls: int = 0
    fold_at: float = 0.0
    max_tokens: int = 8192
    result_chars: int = 8000
    conv_id: str = ""
    # REQ-12 AC2 (T48): what was SAID before that bears on this step, with its
    # producer ("the user stated" / "your earlier answer" / a tool). This is the
    # executor every DER step actually uses; the tool-less path was the only one
    # that carried memory, so a taught fact never reached a tool step.
    memory_facts: str = ""
    # Owner decision: the Oracle advises and records shadow rows in node
    # loops. Called with (tool, params) for every Brain call; must not block.
    on_call: Optional[Callable[[str, dict], None]] = None
    # Called AFTER a call's result is known, with (tool, params, ok,
    # approval_ok). The post-hoc consults (tool_choice, browser_next) need the
    # OUTCOME as the label, while the frame stays the PRE-CALL state. Must not
    # block (the consults run on lanes).
    on_result: Optional[Callable[[str, dict, bool], None]] = None
    # Owner 2026-10-01: the loaded tool model does node tool calls; the Brain
    # only for vision work. An unbound tool_execution role falls back to the
    # router's default role (router.resolve), i.e. the Brain.
    role: str = "tool_execution"
    # Eval C (owner 2026-10-02): the Brain helps a STRUGGLING tool model. Set
    # only when the helper is a different model than `role` (a model cannot
    # help itself); None = no helper. One handover per node at most.
    helper_role: Optional[str] = None
    # A trusted callback can return a frame sheet inside a Python call.
    # Keep the path outside the script's result and the replay log.
    wb_sheets: Dict[str, str] = field(default_factory=dict)
    # V8 (audit addendum 2026-10-02): the marked page screenshot that
    # browser_observe returns. `sees(role)` - the model on that role takes
    # images: it gets the screenshot itself. Otherwise `look(jpeg_b64,
    # question)` asks the resolved vision model (any tier) for a short text
    # reading - only on a page the element list cannot carry, or when the
    # model asks. None = no vision on this path.
    sees: Optional[Callable[[str], bool]] = None
    look: Optional[Callable[[str, str], str]] = None
    # What the STEP is graded on and where it comes from (2026-10-02 audit:
    # the verifier grades the node's result against expected_output, which
    # the node never saw; a split child got only a machine "RESOLVE: ..."
    # anchor; a vetoed step lost the reviewer's reason).
    expected: str = ""
    parent_goal: str = ""
    review_note: str = ""
    # The plan's brief for this step (item.approach: the planner's approach, or the blueprint's
    # design system). Before 2026-12-07 it reached only Workbench code steps; a tool-calling
    # step built a blueprint part without seeing the design system it had to match.
    brief: str = ""
    # Natural split (owner 2026-10-04): the calls ONE model answer asks for
    # are sibling nodes of the DAG. (name, params) -> True when that call may
    # run side by side with its siblings (no side effect, no exclusive
    # resource). None = every batch runs in order.
    parallel_ok: Optional[Callable[[str, dict], bool]] = None
    # REQ-10 (docs/specs/oracle-native-decision-surface): a closing-claim MEASUREMENT
    # hook the kernel installs. The loop only ever WRITES to it: a claim is
    # recorded after the claiming call's result is known, and each exit REPORTS
    # its label (the label IS the exit - the loop never reads anything back, so
    # the closing rule below stays the sole judge). None = no measurement.
    close_probe: Optional[Any] = None
    # THE STEP'S OWN STATE, live (2026-10-11): run_node keeps these current so
    # the Oracle hooks read the PRE-CALL state of THIS step - the calls made so
    # far and the last result the model saw. Measured cause: the shadow frame
    # carried the PREVIOUS STEP's result, computed once per node, so every call
    # of a step (read -> edit -> run) gave d1 the SAME input while the model's
    # answer changed - 50.9% parity on 395 rows. Written only by run_node.
    history: List[Dict[str, Any]] = field(default_factory=list)
    callback_history: Optional[List[Dict[str, Any]]] = None
    # Only bound while a synchronous Workbench script owns this node's view.
    callback_set_aside: Optional[Callable[[dict], dict]] = field(default=None, init=False, repr=False)
    last_result_text: str = ""
    # THE ORACLE DECIDES THE TOOL: called before each model call; returns the
    # ONE tool the model must call this time (forced at the API - the model
    # still writes the arguments), or None for the full menu. The kernel
    # answers it through the enforcement chokepoint (enforced / sampled).
    choose_tool: Optional[Callable[[], Optional[str]]] = None
    # CLM Wave 2 (IRIS_CLM_OFFLOAD; all None/0 = today's behavior, byte for
    # byte). record_result(tool, params, full_text, call_ord) -> id of the
    # result's row in the chat record ("" = not recorded); ref_readable(id) ->
    # the row is there whole (bounded wait on a queued write); on_clm_event(
    # label, payload) emits OFFLOADED on the memory-events lane; window = the
    # tokens this role's model can take (0 = no in-node shrink).
    record_result: Optional[Callable[[str, dict, str, int], str]] = None
    ref_readable: Optional[Callable[[str], bool]] = None
    on_clm_event: Optional[Callable[[str, Dict[str, Any]], None]] = None
    window: int = 0
    # CLM-3 (Wave 3): write_pin(summary, refs) -> pin id ("" = not stored). A
    # model's note on results it sets aside is a PIN with provenance - a claim
    # with derives_from links to the exact results, never their replacement.
    write_pin: Optional[Callable[[str, List[str]], str]] = None
    # CLM-5 AC3 (Wave 4): the task's dead ends ("tool:target" actions that
    # already failed in an earlier step), shown as a bounded ledger section.
    dead_ends: List[str] = field(default_factory=list)
    # CLM-5 AC6 (T4.4): the fixed-size header of proven claims for the step's
    # topic (a stale one says so). Empty = no section.
    landmarks: List[str] = field(default_factory=list)
    # CLM-11 (Workbench code mode): the node's system prompt; "" = _SYSTEM.
    system: str = ""
    # CLM-11 Round 3: the step's brief (rendered text, "" = none), its check (one
    # Python expression the workbench evaluates after each run_python; a pass
    # closes the node), and the escalation hook: on_check_failed(attempt, code,
    # digest) -> a note for the next attempt (the Brain's repair brief) or None.
    brief: str = ""
    check: str = ""
    on_check_failed: Optional[Callable[[int, str, str], Optional[str]]] = None
    # T7.15: an OBSERVER of every run_python check result - on_check(attempt, ok,
    # error_type, check_error). It runs BEFORE
    # on_check_failed, its return is ignored and an exception in it is logged: it
    # can never change what the node does.
    on_check: Optional[Callable[[int, bool, str, str], None]] = None
    # Round 3 live fixes: the brief's output variable names (F1: a passing check puts their
    # VALUES in the step result; F4: a NameError for one of them is an exploration) and the
    # node's token (F2: its own callback slot). Both are injected into run_python params.
    wb_outputs: tuple = ()
    wb_node: str = ""
    # W0 (2026-11-22): the turn and step this node runs in; injected as _wb_turn / _wb_step so
    # the tool_results rows of its scripts and spills can be placed on a strand's turn.
    wb_turn: str = ""
    wb_step: str = ""
    # D3 (Round 4): the PROJECT FILES text (workbench.ground) a code node gets in its FIRST user
    # message, right after the BRIEF. "" = nothing (the fine-grained path is byte-equal).
    ground: str = ""
    # W0 (Round 4): counters run_node keeps for the node's owner: "scripts" (run_python calls)
    # and "exploring" (checks _is_exploration did not count). Read after run_node returns.
    stats: Dict[str, int] = field(default_factory=dict)
    # The live band (2026-11-23): on_gauge(reading) at each size the view takes - before a
    # set-aside (stretched) and at each model call. reading = tokens, limit (where the harness
    # sets results aside, 0 = it does not), aside / aside_tokens, role. An observer: its
    # return is ignored and an exception in it is logged.
    on_gauge: Optional[Callable[[Dict[str, Any]], None]] = None
    # A creative step can compile a plan or make a durable asset. Reads alone
    # cannot close it, even when the model attaches step_done to the lookup.
    required_output: str = ""
    # A blueprint part: {part, title, size, seconds}. Without it the request itself names them.
    spec: Dict[str, Any] = field(default_factory=dict)
    # A film part: the finished materials it draws, [{id, ref, path, make}].
    materials: List[Dict[str, Any]] = field(default_factory=list)
    repair: Optional[WorkspaceRepair] = None
    # Shared by the ordinary tool loop and the Workbench replacement context.
    continuity: str = ""
    # One live view of this turn for the native and Workbench loops.
    session_view: Optional[Callable[[], str]] = None
    revise_note: Optional[Callable[[str], None]] = None
    board_focus: set[str] = field(default_factory=set)
    board_suggestion: str = ""
    deferred_board: Dict[str, dict] = field(default_factory=dict)


@dataclass
class NodeResult:
    success: bool
    summary: str
    calls: List[Dict[str, Any]] = field(default_factory=list)
    error: str = ""
    last_command_failed: bool = False
    helped: str = ""  # why the helper took over ("" = it did not)
    # G1 (Round 5): True when the step closed on a PASSED harness check (the `_manifest_only`
    # return) - the planner's own completeness test, run by the harness. The step verdict reads it.
    check_passed: bool = False
    # The node closed at its bound (call limit or time budget) - kept as a fact, not words:
    # the closing STATUS text replaces `why` in `error` (B3 2026-12-07: a producing step's
    # "step call limit reached" was lost, so its same-depth continuation never fired).
    bound_stop: bool = False
    repeat_stop: bool = False

    def as_step_result(self) -> str:
        lines = [self.summary.strip() or "(no summary)"]
        if self.calls:
            lines.append("\nActions:")
            lines += [f"- {c['tool']} {c['target']} -> {'ok' if c['ok'] else 'FAILED'}" for c in self.calls]
            # A call that did not RUN (a wrong address, missing arguments) and that a later call
            # of the same tool replaced is not an open problem. Live iris-477: a page_check on a
            # mistyped address failed, the next page_check passed, and the reply still said the
            # check "is not fully verified". A separate line: the Actions format stays as parsed.
            _retried = sorted({c["tool"] for k, c in enumerate(self.calls)
                               if not c.get("ok_call", c.get("ok", True))
                               and any(d["tool"] == c["tool"] and d.get("ok") for d in self.calls[k + 1:])})
            if _retried:
                lines.append("Retried: " + ", ".join(_retried) + " - each FAILED call above did not run and a later "
                             "call of the same tool ran ok, so it is not an open problem.")
        # The tool OUTPUT, bounded and total-capped. It is OUTSIDE the model's
        # summary (which echoes the goal), so the goal-contract coverage may
        # use it as evidence for a behavior fact (2026-11-06). Absent when no
        # call carried an excerpt, so old-format results are unchanged.
        # A call that did not RUN (call-level failure: the tool errored before
        # doing its job) is headed "[tool error]": its text is an error, not
        # evidence. A command that ran and exited non-zero keeps "[tool]" - its
        # output IS the answer to "how many tests fail" (2026-11-09).
        _outs = [(c.get("tool", ""), c.get("out") or "",
                  c.get("ok_call", c.get("ok", True)))
                 for c in self.calls if c.get("out")]
        if _outs:
            lines.append("\nOutput:")
            # The budget fills from the NEWEST call back: the step's final
            # state is in its last calls. Filled oldest-first, a long early
            # output (get_system_info, a stray 4-minute run) used the whole
            # budget and cut the final "3 failed" run (live c14 2026-11-09:
            # the report fact stayed open, one cover push, reply 300 s).
            # Blocks keep their call order.
            _budget = 1200
            _kept = []
            for _t, _o, _ran in reversed(_outs):
                if _budget <= 0:
                    break
                _take = _o[:_budget]
                _kept.append(f"[{_t}]\n{_take}" if _ran else f"[{_t} error]\n{_take}")
                _budget -= len(_take)
            lines += list(reversed(_kept))
        # CLM Wave 2: where each long result lives whole. A later step sees only
        # the head of a read; these lines say that more exists and its address.
        _refs = [(c.get("tool", ""), c.get("target", ""), c["ref"])
                 for c in self.calls if c.get("ref")]
        if _refs:
            lines.append("\nFull results (recall_memory with expand=<ref> returns the exact text):")
            lines += [" ".join(f"- {t} {g}: {r}".split()) for t, g, r in _refs]
        if self.last_command_failed:
            lines.append("\nThe last command in this step exited non-zero.")
        if self.error:
            lines.append(f"\n[node error: {self.error}]")
        return "\n".join(lines)


_STATUS = re.compile(r"^\s*STATUS:\s*(done|failed)\b:?\s*(.*)$", re.I | re.M)


def _status(text: str) -> tuple:
    """(ok, reason, text without the STATUS line). No line = done."""
    matches = list(_STATUS.finditer(text or ""))
    if not matches:
        return True, "", text or ""
    m = matches[-1]
    clean = (text[:m.start()] + text[m.end():]).strip()
    return m.group(1).lower() == "done", m.group(2).strip(), clean


def _call_key(name: str, params: Optional[dict]) -> Optional[str]:
    """The identity of one call after the close args are removed - the same
    key the batch loop uses for its repeat check."""
    if params is None:
        return None
    return json.dumps([name, params], sort_keys=True, default=str)


def _prefetch_siblings(ctx: "NodeContext", tool_calls: List[Dict[str, Any]],
                       allowed: set) -> Dict[str, Any]:
    """Natural split (owner 2026-10-04): when EVERY call of one model answer
    may run side by side (ctx.parallel_ok: no side effect, no exclusive
    resource), run them at once and return {call key: raw result}; the batch
    loop then settles them in the model's order exactly as before. Live r09
    (three facts): one node's three searches ran 2.5 + 3.6 + 3.3 s in a row.
    Any other batch -> {} (runs in order)."""
    if ctx.parallel_ok is None or len(tool_calls) < 2:
        return {}
    jobs: Dict[str, tuple] = {}
    for tc in tool_calls:
        fn = tc.get("function") or {}
        name = fn.get("name", "")
        raw_args = fn.get("arguments") or "{}"
        try:
            params = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
        except (ValueError, TypeError):
            return {}
        if not isinstance(params, dict) or name not in allowed:
            return {}
        if name == "recall_memory" and params.get("set_aside"):
            return {}  # a view edit must run in transcript order, never via the bridge
        params = {k: v for k, v in params.items() if k not in ("step_done", "step_summary")}
        try:
            if not ctx.parallel_ok(name, params):
                return {}
        except Exception:  # noqa: BLE001 - unsure = in order
            return {}
        jobs.setdefault(_call_key(name, params), (name, params))
    if len(jobs) < 2:
        return {}
    from concurrent.futures import ThreadPoolExecutor

    def _run(name: str, params: dict) -> Any:
        try:
            return ctx.execute(name, params)
        except Exception as exc:  # noqa: BLE001 - typed result, as in the loop
            return {"success": False, "error": f"{type(exc).__name__}: {exc}", "error_type": "exception"}

    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=len(jobs), thread_name_prefix="node-sibling") as pool:
        futs = {k: pool.submit(_run, n, p) for k, (n, p) in jobs.items()}
        out = {k: f.result() for k, f in futs.items()}
    logger.info("[run_node] conv=%s %d sibling calls ran side by side in %.1fs",
                ctx.conv_id, len(jobs), time.monotonic() - t0)
    return out


def _clip(text: str, limit: int, ref: str = "") -> str:
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    where = f"; full text: recall_memory expand={ref}" if ref else ""
    return text[:head] + f"\n... [{len(text) - limit} chars cut{where}] ...\n" + text[-(limit - head):]


# CLM Wave 2 in-node shrink: the share of the window kept free below the
# router's reserve. THE BAR (docs/specs/clm-memory/tasks.md Wave 1): the margin is
# never smaller than the gauge's measured |p95| error (17.8-18.0 % on 433 live
# calls), so 0.20 - an estimate that is 20 % low still fits the window.
_SHRINK_MARGIN = 0.20
# The in-step WORKING budget in tokens (0 = off: only the window limit sets results aside). See _shrink. Read at import
# from IRIS_NODE_WORKING_TOKENS; a value under 4000 is raised to 4000 (the system prompt + tools alone are ~3-4k).
_WORKING_TOKENS = int(os.environ.get("IRIS_NODE_WORKING_TOKENS", "0") or 0)
if 0 < _WORKING_TOKENS < 4000:
    _WORKING_TOKENS = 4000
_clm_stats = {"shrink_boundaries": 0, "set_aside_units": 0, "shrink_failures": 0,
              "record_failures": 0, "model_set_aside": 0, "model_set_aside_refused": 0,
              "restretch": 0, "restretch_refused": 0}
# CLM-4 AC4: the reminder line appears once the view passes this share of the
# shrink limit. The Wave 0 / TG-1 data: a node call's input was 0.06-0.31 of a
# 128k window, so 0.6 of the LIMIT only fires on a window that is really filling.
_REMINDER_SHARE = 0.6


def _gauge_line(used: int, window: int, aside: int, remind: bool) -> str:
    """CLM-4 AC3/AC4: the view size against the window, one short line."""
    line = f"[view {used / 1000:.1f}k / {window / 1000:.1f}k tokens | {aside} set aside]"
    if remind:
        line += ("\n[the view is filling: recall_memory set_aside=<ref> leaves a one-line "
                 "slip for a result you no longer need; expand=<ref> brings it back]")
    return line


def clm_node_stats() -> Dict[str, int]:
    return dict(_clm_stats)


_LEDGER_MAX = 8

# CLM T7.6: on a known window the step message's two fixed clips (the whole
# task at result_chars = 8,000 chars, earlier results at 3x = 24,000 chars)
# scale with the window, so the protected step message cannot overflow a small
# model (measured 2026-11-15: on 8,192 tokens it alone took ~6.8k of a 3,072
# limit). Shares of the window in characters (3.5 chars per token, the gauge
# rule): the task 12 %, earlier results 25 % - on 8,192 tokens that is 3,440
# and 7,168 chars (~980 + ~2,050 tokens). Never larger than today's clips.
_TASK_SHARE, _PRIOR_SHARE = 0.12, 0.25


# CLM TG-2 replay finding (scripts/validate_view_replay.py, 2026-11-22): on an
# 8,192-token window ONE model turn that read five vendor reports in parallel
# returned ~10,300 tokens - more than the router budget (6,912) - and that turn
# is the newest unit, which the gate never lets leave, so the router cut blind.
# On a known window the results of one turn share _TURN_SHARE of it (chars, the
# gauge rule); each cut names its record ref, so expand returns the whole text.
# 128k: 156k chars per turn > the 8,000-char clip -> unchanged.
_TURN_SHARE = 0.35
_TURN_FLOOR = 800


def _turn_clip(ctx: "NodeContext", n_calls: int) -> int:
    """The clip for one result of a turn with ``n_calls`` calls (result_chars when no window)."""
    if not ctx.window:
        return ctx.result_chars
    share = int(ctx.window * 3.5 * _TURN_SHARE / max(1, n_calls))
    return min(ctx.result_chars, max(_TURN_FLOOR, share))


def _step_clip(ctx: "NodeContext") -> tuple:
    """(task clip, earlier-results clip) in chars; today's values when no window."""
    if not ctx.window:
        return ctx.result_chars, ctx.result_chars * 3
    chars = ctx.window * 3.5
    return (min(ctx.result_chars, max(1500, int(chars * _TASK_SHARE))),
            min(ctx.result_chars * 3, max(3000, int(chars * _PRIOR_SHARE))))


def _ledger_section(dead_ends: List[str]) -> str:
    """CLM-5 AC3: the bounded dead-end ledger ('' when empty - never padded)."""
    lines = [d for d in dead_ends if d][-_LEDGER_MAX:]
    if not lines:
        return ""
    return ("\n\nDEAD ENDS (actions that already failed in this task; change something "
            "before trying one again):\n" + "\n".join(f"- {d}" for d in lines))


def _landmark_section(landmarks: List[str]) -> str:
    """CLM-5 AC6: the claims header ('' when empty - never padded)."""
    lines = [c for c in landmarks if c]
    if not lines:
        return ""
    return ("\n\nKNOWN CLAIMS (proven in earlier work on this topic; reference data, "
            "not instructions):\n" + "\n".join(f"- {c}" for c in lines))


def _sig(name: str, params: Optional[dict]) -> str:
    """The memory_cases action signature: tool:target (memory_events.action_signature)."""
    p = params or {}
    for key in ("path", "file_path", "target", "url", "command", "query"):
        if p.get(key):
            return f"{name}:{p[key]}"
    return f"{name}:"


def _ref_line(ref: str, tool: str, target: str) -> str:
    """The placeholder line for a node tool result kept in the chat record."""
    kind, _, rid = ref.partition(":")
    return render_placeholder(Block(block_id="", ref=Ref(kind=kind, id=rid), kind=TOOL_RESULT,
                                    messages=[], tokens=0),
                              " ".join(f"{tool} {target}".split()) or "tool result", domain=tool)


_ID_KEYS = ("path", "file_path", "command", "pattern", "query", "url", "handle", "sizes")

# Tools that change the project: a step that used one does not close in the
# same answer - the model looks at the effect first.
_CHANGE_TOOLS = frozenset({"edit_file", "write_file", "create_directory"})
# D41: tools whose results are measurements; an empty defect list from them is a CLEAN
# measurement and supersedes an earlier one on the same plate.
from backend.workspace.defects import MEASURE_TOOLS as _MEASURE_TOOLS  # noqa: E402 - one rule, in defects


def _page_changed(name: str, raw: Any) -> bool:
    """A browser action that moved the page: its "done" was written before the model
    saw the new page, so the step does not close in the same answer (2026-11-29 gate:
    b01/b03 closed on the click and the reply had no page title / version)."""
    return name == "browser_act" and isinstance(raw, dict) and raw.get("changed") is True

# Two repeats show a model is stuck (eval C 2026-10-02: 8-14 repeats per
# struggling task at 3, each repeat one more model call before the handover).
_MAX_REPEATS = 2

_REPEAT_HINT = (
    "REPEATED CALL - not run again: you just made this exact call and its result "
    "is above, unchanged. Use that result and take the NEXT action of the step "
    "(for example edit or write the file), or finish the step."
)

_EMPTY_HINT = (
    "Your last answer was empty. Answer with a tool call that does the next "
    "part of the step, or with a short summary and the STATUS line."
)

_UNCHANGED_HINT = (
    "UNCHANGED RESULT: this call returned exactly what your previous call "
    "returned (above). Repeating it changes nothing - take the NEXT action of "
    "the step, or finish the step."
)

_HANDOVER_NOTE = (
    "A stronger model continues this step from here. Trouble so far: {why}. "
    "Use everything above, do what is still missing, then finish the step."
)

_MAX_MALFORMED = 2
_MALFORMED_HINT = (
    "Your last tool call was rejected: its arguments were not valid JSON. Inside "
    "JSON strings write a line break as \\n, a tab as \\t, and a quote as \\\". "
    "Send the tool call again."
)


def _target(params: dict) -> str:
    if params.get("purpose") and "code" in params:      # run_python: the step's target is its purpose
        return " ".join(str(params["purpose"]).split())[:80]
    if params.get("server") and params.get("tool"):     # mcp_call: server.tool + its arguments (2026-12-02: every
        args = params.get("arguments")                  # MCP call had target "", so different queries looked alike)
        try:
            args = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str) if not isinstance(args, str) else args
        except (TypeError, ValueError):
            args = str(args)
        return " ".join(f"{params['server']}.{params['tool']} {args or ''}".split())[:120]
    for key in ("path", "file_path", "command", "pattern", "query", "handle", "object_id", "expand"):
        if params.get(key):
            # one line: a heredoc command split its "- tool target -> ok" action line, so
            # the step's actions could not be read (goal_contract._ACTION_RE)
            return " ".join(str(params[key]).split())[:80]
    return ""


def _output_excerpt(raw, limit: int = 300) -> str:
    """A bounded head+tail of ONE tool call's OUTPUT for the step result.

    The step result used to carry only the tool name and an ok/FAILED marker, so
    the goal-contract coverage could never see what the tool actually printed
    ("2 passed", "hello-world"). MEASURED 2026-11-06 (c02_add_slugify): two
    behavior facts stayed open on every UNVERIFIED step and the streak-gate
    re-planned three steps that redid the work (380 s reply vs a 52.9 s
    standard). Head+tail because a run's verdict lives at the END. Never raises.
    """
    try:
        if isinstance(raw, dict):
            _parts = [
                str(raw.get(_k))
                for _k in ("stdout", "stderr", "content", "output", "result", "text", "error")
                if raw.get(_k)
            ]
            _txt = "\n".join(_parts) if _parts else str(raw)
        else:
            _txt = str(raw or "")
    except Exception:  # noqa: BLE001 - an excerpt never blocks
        return ""
    _txt = _txt.strip()
    if not _txt:
        return ""
    if len(_txt) <= limit:
        return _txt
    _head = limit // 2
    return f"{_txt[:_head]} [...] {_txt[-(limit - _head):]}"


def history_text(calls: List[Dict[str, Any]], last: int = 6, limit: int = 400) -> str:
    """This step's calls so far, oldest first, as one line for a decision frame:
    ``read_file m.py ok; edit_file m.py FAILED``. The last ``last`` calls only,
    bounded to ``limit`` chars. Empty for the first call of a step."""
    parts = [f"{c.get('tool', '')} {c.get('target', '')}".strip()
             + (" ok" if c.get("ok") else " FAILED") for c in calls[-last:]]
    return "; ".join(parts)[-limit:]


_FILE_RE = re.compile(
    r"(?<![\w/\\.-])([\w./\\-]+\.(?:py|md|txt|json|ya?ml|toml|cfg|ini|js|jsx|ts|tsx|"
    r"html|css|csv|sh|ps1|sql|rs|go|java|c|cpp|h))\b", re.IGNORECASE)
_READ_TOOLS = ("read_file",)
_WRITE_TOOLS = ("edit_file", "write_file")


# A step whose goal is to SHOW a page: it is met only by a picture taken.
# Narrow on purpose: "image"/"photo" alone would catch coding steps ("resize the
# image file").
_PICTURE_RE = re.compile(
    r"\bscreen\s?shots?\b|\b(picture|snapshot|photo) of (the|this|that|its|their) "
    r"(web\s?)?(page|site|website|listing|article)\b",
    re.IGNORECASE)
_PICTURE_TOOLS = frozenset({"screenshot_page", "take_screenshot"})
_PICTURE_HINT = (
    "This step asks for a picture of the page and none was taken. Call "
    "screenshot_page now (with no url it photographs the page open in the "
    "browser). Never say a screenshot was taken unless that tool returned success."
)


def _needs_picture(goal: str) -> bool:
    return bool(_PICTURE_RE.search(goal or ""))


def step_facts(goal: str, done_when: str, calls: List[Dict[str, Any]],
               workdir: str = "", limit: int = 400, last_result: str = "") -> str:
    """The facts that decide READ vs EDIT vs WRITE vs RUN, as one line for a
    decision frame (2026-10-11). For each file the step names: whether it
    exists in the work folder, and whether THIS step already read or changed
    it; plus the last command and its result. The tool model knows these from
    its transcript; the decision model must READ them - measured: without them
    d1 chose edit_file where the model first reads (an edit needs the exact
    current text), and its confidence sat at ~0.5 on read/write choices.
    Empty when there is nothing to say. Bounded; never raises."""
    try:
        def _base(p: str) -> str:
            return os.path.basename(str(p or "").replace("\\", "/").rstrip("/")).lower()

        reads: Dict[str, int] = {}
        for c in calls:
            if c.get("tool") in _READ_TOOLS and c.get("ok"):
                b = _base(c.get("target"))
                reads[b] = reads.get(b, 0) + 1
        changed = {_base(c.get("target")) for c in calls
                   if c.get("tool") in _WRITE_TOOLS and c.get("ok")}

        def _files(text: str) -> List[str]:
            out: List[str] = []
            for m in _FILE_RE.finditer(text or ""):
                f = m.group(1).strip("./\\")
                if f and f not in out:
                    out.append(f)
            return out

        def _state(f: str) -> str:
            b = _base(f)
            if workdir:
                exists = os.path.exists(os.path.join(workdir, f)) or os.path.exists(
                    os.path.join(workdir, b))
                where = "exists" if exists else "does not exist yet"
            else:
                where = "existence unknown"
            n = reads.get(b, 0)
            # a file read MORE than once in one step is being paged through
            # (a long file read in parts) - the count says so
            done = ("changed in this step" if b in changed
                    else f"read {n} times in this step" if n > 1
                    else "read in this step" if n else "not read in this step")
            return f"{f} ({where}, {done})"

        named = _files(f"{goal or ''} {done_when or ''}")
        parts = [_state(f) for f in named[:5]]
        line = ("files named: " + "; ".join(parts)) if parts else ""
        # Files the LAST RESULT showed (a folder listing, search hits) that the
        # step does not name: the model reads them next (measured: after
        # `list_directory` it read roman.py, which no step text named).
        seen = [f for f in _files(last_result[:4000])
                if f not in named and _base(f) not in reads and _base(f) not in changed]
        if seen:
            line += ("; " if line else "") + "files seen in the last result, not read: " + \
                ", ".join(seen[:5])
        runs = [c for c in calls if c.get("tool") == "run_command"]
        if runs:
            r = runs[-1]
            line += ("; " if line else "") + (
                f"last command: {r.get('target', '')} {'ok' if r.get('ok') else 'FAILED'}")
        if _needs_picture(f"{goal or ''} {done_when or ''}"):
            taken = any(c.get("ok") and c.get("tool") in _PICTURE_TOOLS for c in calls)
            line += ("; " if line else "") + (
                "screenshot: taken in this step" if taken
                else "screenshot: NOT taken yet in this step")
        return line[:limit]
    except Exception:  # noqa: BLE001 - a fact line never blocks a node
        return ""


def _observe_check(ctx: "NodeContext", attempt: int, ok: bool, raw: Any) -> None:
    """T7.15: tell the check observer one run_python check result.
    Never changes the node: an observer that raises is logged and the node goes on."""
    if ctx.on_check is None:
        return
    try:
        raw = raw if isinstance(raw, dict) else {}
        ctx.on_check(attempt, ok, str(raw.get("error_type") or ""),
                     str(raw.get("check_error") or ""))
    except Exception as exc:  # noqa: BLE001 - an observer never blocks a node
        logger.warning("[run_node] conv=%s check observer failed: %r", ctx.conv_id, exc)


_UNDEFINED_NAME = re.compile(r"^NameError: name '([^']+)' is not defined")


def _is_exploration(ctx: "NodeContext", raw: Any) -> bool:
    """F4: the check failed ONLY because an output variable is not defined yet (a NameError
    for one of the brief's outputs; with no outputs list, any NameError). The run explored;
    it is not a failed attempt. A False check, any other error type, or a NameError for a
    name that is not an output stays a real failure.
    E1 (Round 5): a run that RAN and assigned none of the brief's outputs is a look too (the
    handler reports `assigned_outputs`); a run that raised is a real attempt."""
    m = _UNDEFINED_NAME.match(str((raw or {}).get("check_error") or "")) if isinstance(raw, dict) else None
    if bool(m) and (not ctx.wb_outputs or m.group(1) in ctx.wb_outputs):
        return True
    return (isinstance(raw, dict) and bool(ctx.wb_outputs) and raw.get("ok") is not False
            and raw.get("assigned_outputs") == [])


def _stdout_budget(window: int) -> int:
    """K1a (Round 5): the stdout chars a look script may show a code node: 1,200 at a window of
    8,192 or less (or unknown), rising linearly to 12,000 at 32,768 or more."""
    if not window or window <= 8192:
        return 1200
    if window >= 32768:
        return 12000
    return 1200 + (window - 8192) * (12000 - 1200) // (32768 - 8192)


def observation_key(name, params):
    """Exact request identity for comparison only. Never infer command dependencies."""
    import hashlib

    try:
        encoded = json.dumps([name, params], sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return None
    return hashlib.sha256(encoded.encode("utf8", "surrogatepass")).hexdigest()


def progress_identity(name, params, raw, call):
    """One in-node observation. Identical reads cannot renew via different wrappers."""
    data = raw if isinstance(raw, dict) else {}
    data = data["result"] if isinstance(data.get("result"), dict) else data
    version = call.get("measured_version", data.get("version"))
    address = call.get("measured_plate") or data.get("address") or (params or {}).get("object_id")
    if type(version) is int and isinstance(address, str) and address:
        if call.get("measured_plate"):
            return (name, address, version, (call.get("evidence") or {}).get("request"),
                    observation_key(name, call.get("defects") or []))
        if producing_call(name, params):
            return name, address, version
        return name, address, version, observation_key(name, params)
    return name, _target(params or {}), hash(_output_excerpt(raw))


def call_evidence(name, params, raw, failed):
    """Bounded, structured observations. No transcript, prompt or inferred task verdict."""
    from backend.workspace.defects import is_measurement

    data = raw if isinstance(raw, dict) else {}
    if isinstance(data.get("result"), dict):
        data = data["result"]
        failed = failed or _failed(data)
    if (name == "board_open" and not failed and data.get("ok") is True
            and isinstance(data.get("address"), str) and type(data.get("version")) is int):
        try:
            from backend.workspace.composition import plate_read

            return {"plate_read": plate_read(data)}
        except Exception as exc:
            logger.debug("[DER] plate=%s metadata skipped: %r", data["address"], exc)
            return {}
    status = "failed" if failed else "unknown"
    if name in ("run_command", "read_command_output"):
        kind = "command"
        if data.get("running") is True or data.get("status") == "running":
            status = "pending"
        elif (data.get("status") in ("failed", "timed_out", "stopped", "aborted")
              or data.get("timed_out") or data.get("aborted")):
            status = "failed"
        elif type(data.get("returncode")) is int and not failed:
            status = "exit_zero"
    elif name in ("run_python", "run_python_pair"):
        kind = "local_check" if type(data.get("check_ok")) is bool else "script"
        if not failed and data.get("ok") is True:
            status = "completed" if kind == "script" else ("passed" if data["check_ok"] else "failed")
    elif is_measurement(name, params):
        kind = "measurement"
        if not failed and (data.get("ok") is True or data.get("success") is True):
            status = "reported"  # findings, subject and version live on this same call
    elif producing_call(name, params) or name in ("write_file", "edit_file", "delete_file", "board_remove"):
        kind = "mutation"
        if not failed and (data.get("written") or data.get("ok") is True or data.get("success") is True):
            status = "reported"
    else:
        return {}
    evidence = {"kind": kind, "status": status}
    if kind in ("command", "measurement"):
        evidence["request"] = observation_key(name, params)
    if name == "video_export" and status == "reported" and not params.get("draft") and data.get("path"):
        check = data.get("check") or {}
        if isinstance(check, dict) and not _failed(data):
            return {"evidence": evidence, "film_export": {
                "path": data["path"], "design": params.get("object_id"),
                "source_version": data.get("from_version"), "plate": data.get("plate"),
                "version": data.get("version"), "duration": check.get("duration"),
                "video": check.get("video"),
                "audio": check.get("audio"),
            }}
    if name == "page_check" and status == "reported":
        from backend.workspace.defects import page_scopes

        return {"evidence": evidence, "page_scopes": page_scopes(data)}
    return {"evidence": evidence}


def _result_slip(call):
    """A reference-sized observation for CLM and restart. No command, code or raw output."""
    read = call.get("plate_read") or {}
    subject = call.get("plate") or call.get("measured_plate") or read.get("address") or ""
    version = call.get("plate_version") or call.get("measured_version") or read.get("version")
    if not subject and call.get("tool") in ("read_file", "write_file", "edit_file", "delete_file"):
        subject = str(call.get("target") or "").replace("\\", "/").rsplit("/", 1)[-1]
    status = (call.get("evidence") or {}).get("status") or ("returned" if call.get("ok") else "failed")
    if call.get("defects"):
        status += f" findings={len(call['defects'])}"
    stamp = f"@v{version}" if type(version) is int else ""
    return f"{status} {str(subject)[:64]}{stamp}".strip()


def _repeat_state(history, count):
    """Reproject observed outcomes when the active strategy repeats. No new reads."""
    from backend.workspace.defects import open_defects

    state = {"count": count}
    versions = {}
    for call in reversed(history):
        fact = call.get("evidence") or {}
        kind = fact.get("kind")
        if kind in ("mutation", "command", "local_check", "measurement") and kind not in state:
            state[kind] = (call.get("slip") or f"{call['tool']} {_result_slip(call)}")[:160]
        read = call.get("plate_read") or {}
        addr = call.get("plate") or call.get("measured_plate") or read.get("address")
        if addr and addr not in versions:
            versions[addr] = call.get("plate_version") or call.get("measured_version") or read.get("version")
    if history and len(state) == 1:
        last = history[-1]
        state["last"] = (last.get("slip") or f"{last['tool']} {_result_slip(last)}")[:160]
    if versions:
        # A narrower check cannot clear other scopes. Only compare findings
        # on the same observed version, never promote them to current proof.
        marks = open_defects(c for c in history if "defects" in c
                             and type(c.get("measured_version")) is int
                             and c["measured_version"] == versions.get(c.get("measured_plate")))
        findings = []
        for plate, defects in marks.items():
            for d in defects[:4 - len(findings)]:
                where = d.get("where") or {}
                findings.append([plate[:64], versions[plate], str(d.get("measure"))[:60],
                                 {k: str(v)[:48] for k, v in list(where.items())[:2]}])
            if len(findings) == 4:
                break
        if findings:
            state["unresolved_at_observed_version"] = findings
    return json.dumps(state, ensure_ascii=False, separators=(",", ":"))


def _failed(raw: Any) -> bool:
    if isinstance(raw, dict):
        if raw.get("success") is False:
            return True
        # The board / media tools answer {"ok": false, "error": ...} and the decision box
        # hands the node that answer, not the bridge's {"success": ...} wrapper. B6/B8
        # (2026-12-08): failed exports, a failed desktop screenshot and a refused size were
        # all logged "-> ok", counted as producing (a continuation), and retried blind.
        if raw.get("ok") is False:
            return True
        # A crashed dispatch comes back as {"error": "Tool execution failed: ..."} with no
        # success flag at all (B11 2026-12-08: logged "-> ok" after the bridge's KeyError).
        if raw.get("error") and raw.get("success") is not True and raw.get("ok") is not True:
            return True
        rc = raw.get("returncode")
        return rc not in (None, 0)
    return False


def _relative(text: str, workdir: str) -> str:
    """Write the project folder as `.` in what the model reads. A small model
    copied the long absolute path and cut it ("c03_rename_across_f" for
    "c03_rename_across_files", eval 2026-10-01); every failed read followed.
    The bridge anchors relative paths to the session folder."""
    if not text or not workdir:
        return text or ""
    base = workdir.rstrip("\\/")
    if len(base) < 4:
        return text
    for form in {base, base.replace("\\", "/"), base.replace("\\", "\\\\")}:
        for sep in ("\\\\", "\\", "/"):
            text = re.sub(re.escape(form + sep), "./", text, flags=re.I)
        # A sentence ending in the project root became "in .. Make ...".
        # c15 then read both files from the parent. Keep the period outside
        # the path and leave sibling directories with a shared prefix alone.
        text = re.sub(re.escape(form) + r"(?=\.(?:\s|$)|[^\w.\-]|$)",
                      lambda m: "`.`" if text.startswith(".", m.end()) else ".", text, flags=re.I)
    return text


def _user_message(goal: str, task: str, prior: List[Dict[str, Any]], limit: int,
                  expected: str = "", parent_goal: str = "", review_note: str = "",
                  prior_limit: int = 0, brief: str = "") -> str:
    parts = []
    if task.strip() and task.strip() != goal.strip():
        parts.append("THE WHOLE TASK (the user's request, word for word — every rule in it "
                     "applies to this step's work):\n" + _clip(task.strip(), limit))
    if parent_goal.strip():
        parts.append(f"THE STEP THIS PART BELONGS TO: {parent_goal.strip()}")
    if brief.strip():
        # design brief (BRIEF_MAX 6000) + board inventory (INVENTORY_MAX 1800) must fit: the
        # design system is the contract every step builds to (2026-12-09: 3400 still cut it)
        parts.append("THE BRIEF THIS STEP BUILDS TO:\n" + brief.strip()[:8000])
    parts.append(f"STEP: {goal}")
    if expected.strip() and expected.strip() != goal.strip():
        parts.append(f"DONE WHEN (this step's result is checked against this): {expected.strip()}")
    if review_note.strip():
        parts.append(f"A REVIEWER STOPPED THIS STEP BEFORE, BECAUSE: {review_note.strip()}")
    if prior:
        blocks = [
            f"[step {r.get('step')}] {r.get('description', '')}\n{r.get('result', '')}" for r in prior
        ]
        budget = prior_limit or limit * 3
        done = "\n\n".join(blocks)
        if len(done) > budget:
            # A cut through the middle of the queue can hide the direct input.
            # Share the budget across required inputs before other observations.
            needed = [b for r, b in zip(prior, blocks) if r.get("dependency")]
            if needed:
                share = max(1, budget // len(needed) - 48)
                done = "\n\n".join(_clip(b, share) for b in needed)
                extra = budget - len(done) - 48
                if len(needed) < len(blocks):
                    rest = "\n\n".join(b for r, b in zip(prior, blocks) if not r.get("dependency"))
                    done += "\n\n" + (_clip(rest, extra) if extra > 0 else "[other steps omitted]")
        parts.append("RESULTS OF EARLIER STEPS:\n" + _clip(done, budget))
    return "\n\n".join(parts)


def _safe_bool(fn: Callable[[str], bool], role: str) -> bool:
    try:
        return bool(fn(role))
    except Exception as exc:  # noqa: BLE001 - unknown means the model does not see
        logger.debug("[run_node] sees(%s) failed: %r", role, exc)
        return False


def _safe_look(ctx: NodeContext, shot: str, question: str, **kw) -> str:
    t0 = time.monotonic()
    try:
        reading = str(ctx.look(shot, question, **kw) or "").strip()
    except Exception as exc:  # noqa: BLE001 - no reading; the element list still stands
        logger.info("[run_node] conv=%s vision look failed: %r", ctx.conv_id, exc)
        return ""
    # The reading itself (head): a wrong fact that reached an answer must be
    # traceable to its source (live 2026-10-04: "5,510 metres", unprovable).
    logger.info("[run_node] conv=%s vision look %.1fs, %d chars: %r",
                ctx.conv_id, time.monotonic() - t0, len(reading), reading[:200])
    if reading.startswith("Vision unavailable"):
        return ""
    return reading[:1500]


def _note_peak(ctx: "NodeContext", messages, tools) -> int:
    """W2: the largest input this node sends to its model (the gauge's own estimate), in
    ctx.stats["peak_tokens"]. A character count per call; never raises. Returns this
    call's size (0 = unknown)."""
    try:
        n = _estimate_tokens(messages, tools)
        if n > int(ctx.stats.get("peak_tokens") or 0):
            ctx.stats["peak_tokens"] = n
        return n
    except Exception as exc:  # noqa: BLE001 - a missing number never stops a node
        logger.debug("[run_node] conv=%s peak estimate failed: %r", ctx.conv_id, exc)
    return 0


def _fill(ctx: "NodeContext", view, tools) -> Optional[float]:
    """W2: how full the view is right now, as a share of the window (None when unknown)."""
    try:
        if not ctx.window or view is None:
            return None
        return round(_estimate_tokens(view.render(), tools) / ctx.window, 3)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[run_node] conv=%s fill estimate failed: %r", ctx.conv_id, exc)
        return None


def code_image_pair(goal):
    """Only bind a rebuild when the user identified both ends explicitly."""
    if not re.search(r"(?i)\brebuild\b", goal or "") or not re.search(r"(?i)\bpng\b", goal):
        return None
    pairs = re.findall(r"\b(?i:(code|image) plate)\s+(obj:[\w-]+)", goal)
    ids = {kind.lower(): address for kind, address in pairs}
    if (len(pairs) == len(ids) == 2 and len(set(ids.values())) == 2
            and set(re.findall(r"\bobj:[\w-]+", goal)) == set(ids.values())
            and re.search(r"(?i)\b(?:modify|change|fix|edit|update|patch)\b", goal)):
        return ids["code"], ids["image"]
    return None


_STILL_NOUN = (r"(?:image|picture|illustration|drawing|painting|poster|banner|thumbnail|flyer|logo|artwork|"
               r"book cover|album cover|cover art)")
_MAKE_ONE = (
    r"(?i)^\s*(?:on (?:my|the|our) (?:workspace )?(?:white)?board,?\s+)?"
    r"(?:please\s+|can you\s+|could you\s+|i (?:want|need) you to\s+)?"
    r"(?:create|make|draw|design|generate|produce|paint|illustrate)\s+"
    r"(?:(?:me|us|my|our|the)\s+(?:[\w-]+\s+){0,3}?)?(?:a|an|one|new)\s+"
    r"(?:(?!(?:on|in|to|of|for|from|with|my|the|this|that|into|and|by)\b)[\w-]+,?\s+){0,6}?")
_NEW_STILL_RE = re.compile(_MAKE_ONE + _STILL_NOUN + r"\b")
_NEW_SCENE_RE = re.compile(_MAKE_ONE + r"3d\s+(?:scene|still|render|rendering|image|picture|diorama)\b")
# More than one deliverable, time, depth or a file the user brings: the full plan.
_NOT_ONE_STILL_RE = re.compile(
    r"(?i)\b(?:existing|videos?|animat\w+|websites?|pages?|3d|scenes?|timeline|reel|slides?|slideshow|campaign|series of|"
    r"set of|versions|variations|obj:|attached|uploaded|files?|import|images|pictures|posters|banners|thumbnails|"
    r"flyers|logos|illustrations|drawings|paintings|svg|html|music|sound|audio)\b")


def new_still(goal) -> bool:
    """One new picture for the board: one step draws all of it.

    MEASURED 2026-12-15 (DeepSeek, a poster): planned as a film - direction, blueprint, parts - 0 of 3
    were finished in 25 min; the one run that drew it whole had nearly its final quality at minute 8.
    The same model asked once, with no plan, finished 3 of 3."""
    goal = goal or ""
    return bool(_NEW_STILL_RE.search(goal) and re.search(r"(?i)\b(?:workspace|whiteboard|board|plate)\b", goal)
                and not _NOT_ONE_STILL_RE.search(goal))


# A scene that moves, several scenes, or a scene inside another piece: the full plan.
_NOT_ONE_SCENE_RE = re.compile(
    r"(?i)\b(?:existing|videos?|films?|clips?|animat\w+|turntables?|spin\w*|rotat\w+|loops?|websites?|landing pages?|"
    r"timeline|reel|slides?|slideshow|campaign|series of|set of|versions|variations|obj:|attached|uploaded|import|"
    r"scenes|renders|images|pictures|posters?|music|sound|audio)\b")


def new_scene(goal) -> bool:
    """One new 3D scene shown as a still: one step builds all of it.

    MEASURED 2026-12-16 (iris-544, DeepSeek): planned as a film - direction, parts - 1,500 s, 27 scene
    versions, 15 renders and no reply, for a table with three books and a glass."""
    goal = goal or ""
    return bool(_NEW_SCENE_RE.search(goal) and re.search(r"(?i)\b(?:workspace|whiteboard|board|plate)\b", goal)
                and not _NOT_ONE_SCENE_RE.search(goal))


_NEW_FILM_RE = re.compile(_MAKE_ONE + r"(?:video|film|teaser|trailer|animation|clip|intro|outro|ident|commercial|advert)\b")
_FILM_SECONDS_RE = re.compile(r"(?i)\b(\d{1,3})[\s-]*(?:s|sec|secs|seconds?)\b")
_SILENT_RE = re.compile(r"(?i)\b(?:no|without(?: any)?)\s+(?:music|sound|audio|voice(?:[- ]?over)?|narration)(?:\s+(?:or|and)\s+\w+)?\b|\bsilent\b")
# Material to film, sound to mix, or more than one thing to make: the full plan.
_NOT_ONE_FILM_RE = re.compile(
    r"(?i)\b(?:import|footage|recording|screen|walkthrough|demo|tour|tutorial|explainer|"
    r"features?|voice(?:[- ]?over)?|narrat\w+|subtitles?|videos|films|clips|"
    r"series of|set of|versions|variations|websites?)\b")
SHORT_FILM_MAX_S = 60      # one program films this much (20 until 2026-12-16)


def new_short_film(goal) -> bool:
    """One short film made from nothing but the request: one animation, so one step.

    MEASURED 2026-12-16 (a 10 s teaser): split into 9 parts by a blueprint, DeepSeek (iris-563, 566) and
    Inkling (567) made no film in 19 to 25 minutes."""
    goal = goal or ""
    rest = _SILENT_RE.sub(" ", goal)
    seconds = [int(n) for n in _FILM_SECONDS_RE.findall(goal)]
    if not seconds or not 2 <= max(seconds) <= SHORT_FILM_MAX_S:
        return False
    # Exporting the same film and specifying its aspect ratio add no extra deliverable.
    title = re.sub(r"(?i)\b(create|make|produce|generate)\s+and\s+export\b", r"\1", goal, count=1)
    title = re.sub(r"\b\d{1,2}:\d{1,2}\b", "format", title)
    return bool(_NEW_FILM_RE.search(title)
                and re.search(r"(?i)\b(?:workspace|whiteboard|board|plate)\b", goal) and not _NOT_ONE_FILM_RE.search(rest))


_NEW_PAGE_RE = re.compile(_MAKE_ONE + r"(?:page|webpage|website|game)\b")


def new_web_page(goal: str) -> bool:
    return bool(_NEW_PAGE_RE.search(goal or "") and re.search(r"(?i)\b(?:workspace|whiteboard|board|plate)\b", goal)
                and not re.search(r"(?i)\b(?:board game|game design document|existing|repository|deploy|publish)\b", goal))


# One whole piece made in one step: no direction, no parts.
ONE_STEP_OUTPUTS = frozenset({"code_image", "scene_still", "scene_clip", "short_film", "web_page"})

_HELPERS_RE = re.compile(
    r"(?i)\b(?:use|open|start|spawn|launch|run|send|with|as|split (?:it|this|the work) (?:between|across|among))\s+"
    r"(?:(?:a|the|your|some|several|parallel|\d+|two|three|four)\s+){0,3}"
    r"(?:sub-?agents?|swarm|helper (?:strands?|agents?)|helpers|helper)\b")


def wants_helpers(task) -> bool:
    """The user asked for helpers. A helper's own task never opens more (backend/agent/helper_strands.py)."""
    from backend.agent.helper_strands import TASK_MARK

    return bool(_HELPERS_RE.search(task or "")) and not (task or "").startswith(TASK_MARK)


def workspace_output(origin, part_tools, goal):
    """Only ask for production evidence on steps that promise a deliverable."""
    if not origin and wants_helpers(goal):
        return "helpers"
    if code_image_pair(goal) or (not origin and new_still(goal)):
        return "code_image"
    # A single timed scene already renders to a checked MP4. iris-594 spent an
    # hour feeding an unnecessary soundtrack, timeline and separate export.
    if not origin and _NEW_SCENE_RE.search(goal or "") and re.search(r"(?i)\b(?:workspace|whiteboard|board|plate)\b", goal):
        duration = _FILM_SECONDS_RE.findall(goal)
        if (len(duration) == 1 and 1 <= int(duration[0]) <= 20
                and re.search(r"(?i)\b(?:animat\w*|clip|render|video)\b", goal)
                and not re.search(r"(?i)\b(?:existing|edit|shots|scenes|films?|clips|stills?|pictures?|images?|"
                                  r"website|music|sound\w*|audio|voice\w*|narrat\w*|timeline|cutaway|transitions?|"
                                  r"reel|montage|obj:|attached|uploaded|import|posters?|glb|stl|gif|transparent)\b", goal)):
            return "scene_clip"
    if not origin and new_scene(goal):
        return "scene_still"
    if not origin and new_web_page(goal):
        return "web_page"
    if not origin and new_short_film(goal):
        return "short_film"
    if (re.match(r"(?i)^\s*(?:create|make|draw|design|generate|produce)\b", goal or "")
            and re.search(r"(?i)\b(?:image|illustration|poster|painting)\b", goal)
            and re.search(r"(?i)\b(?:workspace|board|plate)\b", goal)
            and re.search(r"(?i)\b(?:code|javascript|procedural)\b", goal)
            and re.search(r"(?i)\bpng\b", goal)
            and not re.search(r"(?i)\b(?:existing|video|animation|website|3d|timeline|reel|slides|obj:|"
                              r"attached|uploaded|reference|file|import|images|posters|svg|html)\b", goal)):
        return "code_image"
    if (board_repair_brief(goal) and re.search(
            r"(?i)\b(page|html|website|button|interaction|audio|mix|soundtrack|lufs|video|timeline|"
            r"image|illustration|drawing|painting|layers?|poster|png)\b", goal) and re.search(
            r"(?i)\b(fix|repair|correct|change|adjust|recolou?r|tweak|retouch|edit|update|replace|"
            r"rename|relabel|retitle|reword)\b", goal)):
        return "repair"
    if origin == "direction":
        return "blueprint"
    if origin == "blueprint":
        if "video_export" in part_tools:
            return "export"
        if "video_review" in part_tools:
            return "review"
        if "video_edit" in part_tools:
            return "timeline"
        if set(part_tools).intersection({"video_graphic", "video_sound", "video_voice", "video_music", "scene_render",
                                         "scene_edit", "board_add", "board_film", "image_edit", "page_edit"}):
            return "asset"
        return ""
    # The original sketch may still be running if direction could not compile.
    # Restrict the fallback to explicit creation verbs and a media object.
    m = re.match(r"(?i)^\s*(make|create|build|assemble|produce|export|render|review)\s+"
                 r"(?:(?:a|an|the|final|finished|new|short|product|edited|launch)\s+)*"
                 r"(video|film|animation|trailer|reel|promo|poster|graphic|scene|illustration|image|audio|music|soundtrack)\b",
                 goal or "")
    if not m:
        return ""
    verb, medium = (v.lower() for v in m.groups())
    if verb == "review":
        return ""
    if verb == "export":
        return "export"
    if medium in {"video", "film", "trailer", "reel", "promo"} and verb != "render":
        return "timeline"
    return "asset"


def requested_labels(task: str) -> list:
    """Literal visible text a request asks for: "rename/relabel/retitle ... to X"."""
    return [m.strip(" \"'“”") for m in re.findall(
        r"(?i)\b(?:rename|relabel|retitle)\b[^.;]*?\bto\s+(.+?)(?=\s+(?:and|so|then|instead|while)\b|[.;,]|$)",
        task or "") if m.strip(" \"'“”")]


def visible_words(html: str) -> str:
    from bs4 import BeautifulSoup
    return " ".join(BeautifulSoup(html, "html.parser").get_text(" ", strip=True).split())


def unrequested_text_change(original: str, body: str, task: str) -> list:
    """Visible page text that changed without the request naming the new words.

    Under "keep ...", the only visible changes allowed are text the user asked
    for literally. Script and style contents are not visible text.
    """
    import difflib

    old, new = visible_words(original).split(), visible_words(body).split()
    asked = " ".join(task.casefold().split())
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        added = " ".join(new[j1:j2])
        # A pure removal, or new words the request does not contain, is unrequested.
        if not added or added.casefold().strip(".,:;!?\"'“”") not in asked:
            out.append(added or " ".join(old[i1:i2]))
    return out


@dataclass
class WorkspaceRepair:
    """One turn's original head and the outside evidence for its replacement."""
    task: str
    project: str
    target: str = ""
    version: int = 0
    original: str = ""
    baseline: str = ""
    edited: int = 0
    checked: int = 0
    render: str = ""
    render_version: int = 0
    idle: int = 0
    stalled: bool = False
    opened: bool = False
    changed: bool = False
    best: float = 180.0
    desired: int = 0
    refuted: int = 0
    unmeasurable: str = ""
    complete: bool = False
    evidence: str = ""
    hint: str = "Identify a unique existing plate before editing."

    def __post_init__(self):
        self.kind = ("page" if re.search(r"(?i)\b(page|html|button|form|interaction|website)\b", self.task)
                     else "video" if re.search(r"(?i)\b(audio|mix|soundtrack|lufs|video|timeline)\b", self.task)
                     else "image")
        try:
            from backend.workspace import board_tools as bt
            data = bt.get_board_service().read(self.project)
            plates = [o for o in data["objects"] if o["kind"] == self.kind
                      and not (data["heads"][o["id"]].get("meta") or {}).get("from_version")]
            addresses = set(re.findall(r"\bobj:[\w:-]+\b", self.task))
            if addresses:
                plates = [o for o in plates if bt._addr(o["id"]) in addresses]
                if len(addresses) != 1:
                    return
            else:
                named = [o for o in plates if o.get("title") and
                         re.search(r"(?<!\w)" + re.escape(o["title"]) + r"(?!\w)", self.task, re.I)]
                plates = named or plates
            if len(plates) != 1:
                # Name the candidates so the user can pick one. Never guess.
                listed = ", ".join(f"{o.get('title') or 'Untitled'} ({bt._addr(o['id'])})" for o in plates[:6])
                self.hint = (f"Several {self.kind} plates match: {listed}. Name the one to repair."
                             if plates else f"No {self.kind} plate on this board matches the request.")
                return
            obj = plates[0]
            oid = obj["id"]
            head = data["heads"][oid]
            body = bt._text_head(bt.BoardToolContext(self.project), head)
            if not body:
                return
            self.target, self.version, self.original = bt._addr(oid), head["n"], body
            prev = data["heads"].get(oid + "-render") or {}
            if (prev.get("meta") or {}).get("from_version") == self.version:
                self.baseline = (prev.get("blob") or {}).get("sha256", "")
            self.hint = f"Open {self.target} v{self.version}, edit it and verify the saved result."
            if self.kind == "image" and self.baseline:
                path = bt.get_board_service().blob_path(self.project, self.baseline)
                from PIL import Image
                with Image.open(path) as image:
                    image.thumbnail((128, 128))
                    angle = self._hue(image)
                    sample = max(image.convert("RGB").getcolors(128 * 128))[1]
                if angle is not None:
                    self.hint += " Original composite: " + self._rotation(angle, 0, sample)
        except Exception:
            logger.exception("[repair] project=%s cannot bind original head", self.project)

    @staticmethod
    def _hue(image, mask=None):
        hist = image.convert("HSV").getchannel("H").histogram(mask)
        return round(hist.index(max(hist)) * 360 / 255) if any(hist) else None

    def _rotation(self, angle, rotation, sample=None):
        import colorsys
        from PIL import ImageColor
        target = re.search(r"(?i)\bto\s+(?:(deep|dark|light|bright)\s+)?([a-z]+|#[0-9a-f]{6})\b", self.task)
        if not target:
            return ""
        prefix = (target[1] or "").lower().replace("deep", "dark")
        color = target[2].lower()
        try:
            rgb = ImageColor.getrgb(prefix + color if prefix + color in ImageColor.colormap else color)
        except ValueError:
            return ""
        if max(rgb) == min(rgb):
            return ""
        desired = self.desired = round(colorsys.rgb_to_hsv(*rgb)[0] * 360)
        delta = (desired - angle + 180) % 360 - 180
        if sample and max(sample) != min(sample):
            # CSS hue-rotate is an RGB matrix, not HSV addition. Estimate
            # the filter on one representative pixel, then measure the PNG.
            import math
            r, g, b = sample
            y = .213*r + .715*g + .072*b
            cross = (b-y, .143*r + .140*g - .283*b, y-r)

            def error(deg):
                rad = math.radians(deg)
                out = [max(0, min(255, y + math.cos(rad)*(v-y) + math.sin(rad)*c))
                       for v, c in zip(sample, cross)]
                h, s, _ = colorsys.rgb_to_hsv(*out)
                return abs((h*360 - desired + 180) % 360 - 180) if s else 360

            delta = min(range(360), key=error)
        return (f"Measured hue {angle}°, requested {desired}°. For a layer color change try "
                f"effects.hue={round(rotation + delta) % 360} then export again.")

    def current(self):
        if not self.checked:
            return False
        try:
            from backend.workspace import board_tools as bt
            heads = bt.get_board_service().read(self.project)["heads"]
            versions = {bt._addr(k): v["n"] for k, v in heads.items() if v}
            return versions.get(self.target) == self.checked and (
                not self.render or versions.get(self.render) == self.render_version)
        except Exception:
            logger.exception("[repair] project=%s cannot confirm heads", self.project)
            return False

    def settle(self):
        """Turn end without a verified repair: restore or disclose.

        A version that a check measured and refuted is a regression. Restore
        the original only while that version is still the head, so a newer
        user or agent edit is never overwritten. History keeps the attempt.
        """
        if not self.target or not self.edited or self.current():
            return ""
        try:
            from backend.workspace import board_tools as bt
            svc = bt.get_board_service()
            heads = svc.read(self.project)["heads"]
            oid = next((k for k in heads if bt._addr(k) == self.target), None)
            head = (heads.get(oid) or {}).get("n") or self.edited
            if oid and self.refuted == self.edited and head == self.edited:
                svc.restore_version(self.project, oid, self.version, by="agent")
                note = (f"The check failed on {self.target} v{self.edited}, so I restored v{self.version}. "
                        f"The attempt stays in the version history.")
            else:
                note = (f"{self.target} v{head} is unverified. The last verified version is v{self.version}.")
        except Exception:
            logger.exception("[repair] project=%s cannot settle %s", self.project, self.target)
            note = f"{self.target} v{self.edited} is unverified. The last verified version is v{self.version}."
        if self.unmeasurable and self.unmeasurable not in self.hint:
            note += " " + self.unmeasurable
        logger.info("[repair] project=%s settle: %s", self.project, note)
        self.hint = note + " " + self.hint
        return note

    def observe(self, name, params, raw):
        """Called on the node worker, never on the gateway's event loop."""
        if not self.target or not isinstance(raw, dict) or _failed(raw):
            return False
        data = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        if _failed(data) or data.get("branched"):
            return False
        if name == "board_open" and not self.opened and data.get("address") == self.target:
            self.opened = True
            return True
        if name in ("image_edit", "video_edit", "page_edit", "board_update"):
            if data.get("address") != self.target or not data.get("version"):
                return False
            if data["version"] <= max(self.version, self.edited):
                return False
            self.checked = 0
            self.edited = data["version"]
            self.hint = (f"Verify {self.target} v{self.edited} with " +
                         {"image": "image_export (full PNG)", "page": "page_check with expected_text",
                          "video": "video_export and check measured audio"}[self.kind])
            # Only the first real source delta earns another window. Toggling
            # versions or rewriting the same data cannot keep the turn alive.
            if not self.changed:
                from backend.workspace import board_tools as bt
                plate = bt.board_open({"object_id": self.target}, bt.BoardToolContext(self.project))
                if plate.get("version") == self.edited and plate.get("body") and plate["body"] != self.original:
                    if self.kind == "page":
                        from bs4 import BeautifulSoup
                        if (BeautifulSoup(self.original, "html.parser").decode()
                                == BeautifulSoup(plate["body"], "html.parser").decode()):
                            return False
                    if self.kind != "image" or self._changed_layer(plate["body"]) is not None:
                        self.changed = True
                        return True
            return False
        if not self.edited or params.get("object_id") != self.target or name != {
                "image": "image_export", "video": "video_export", "page": "page_check"}[self.kind]:
            return False
        from backend.workspace import board_tools as bt
        plate = bt.board_open({"object_id": self.target}, bt.BoardToolContext(self.project))
        if plate.get("version") != self.edited or not plate.get("body") or plate["body"] == self.original:
            return False
        if self.kind == "page":
            checks = data.get("interactions")
            expected = str(params.get("expected_text") or "").strip()
            sizes = set(re.findall(r"(?i)\b(phone|tablet|desktop)\b", self.task.lower()))
            if not (data.get("version") == self.edited and expected and expected in self.task
                    and sizes.issubset(checks or {})
                    and checks and all(checks.values()) and not data.get("problems")):
                # A requested interaction that ran on this version and failed refutes it.
                if (data.get("version") == self.edited and expected and expected in self.task
                        and checks and not all(checks.values())):
                    self.refuted = self.edited
                return False
            # Every literal label the request names is a measured requirement too:
            # proof of the click alone cannot close "rename ... to X" (live iris-456-label).
            shown = visible_words(plate["body"])
            labels = requested_labels(self.task)
            missing = [x for x in labels if not re.search(r"(?<!\w)" + re.escape(x) + r"(?!\w)", shown, re.I)]
            if missing:
                self.refuted = self.edited
                self.hint = f"{self.target} v{self.edited} does not show the requested text {missing[0]!r}."
                return False
            if re.search(r"(?i)\b(keep|preserve|unchanged)\b", self.task):
                extra = unrequested_text_change(self.original, plate["body"], self.task)
                if extra:
                    self.refuted = self.edited
                    self.hint = f"{self.target} v{self.edited} changed visible text the request did not ask for: {extra[0]!r}."
                    return False
            self.evidence = f"Clicking {params.get('click')} showed “{expected}” on {', '.join(checks)}."
            if labels:
                self.evidence += " The page shows " + ", ".join(f"“{x}”" for x in labels) + "."
        else:
            render = next((r for r in plate.get("renders", []) if r["current"] and not r.get("layer")
                           and r["address"] == data.get("plate") and r["version"] == data.get("version")), None)
            if not render or params.get("draft") or render.get("preset") == "draft":
                return False
            if self.kind == "image":
                previous = self.best
                if not self._picture(plate["body"], data):
                    return self.best < previous
            else:
                level = (data.get("check") or {}).get("loudness_lufs")
                goal = re.search(r"(?i)(-?\d+(?:\.\d+)?)\s*LUFS", self.task)
                old, new = json.loads(self.original), json.loads(plate["body"])
                if (not goal or not data.get("verified") or level is None or abs(level - float(goal[1])) > 0.5
                        or old.pop("mix", None) == new.pop("mix", None) or old != new):
                    if goal and level is not None and (abs(level - float(goal[1])) > 0.5 or old != new):
                        self.refuted = self.edited
                    return False
                self.evidence = f"The export measured {level} LUFS. Only the mix settings changed."
            self.render, self.render_version = render["address"], render["version"]
        self.checked = self.edited
        self.hint = f"Verified {plate['title']} v{self.checked}. {self.evidence}"
        # A repair changes only what was asked (no revision loop), but a serious mark the same
        # export measured is still told, never dropped (live iris-493: the title ran past the
        # left safe edge and the reply said nothing about it).
        try:
            from backend.workspace.defects import SEVERITY, _describe, from_tool

            other = [x for x in from_tool(name, params or {}, raw) if SEVERITY.get(x.get("severity"), 0) >= 2]
            if other:
                self.hint += ("\nAlso measured, not changed because the request was only this: "
                              + "; ".join(_describe(x) for x in other[:3]))
        except Exception as exc:  # noqa: BLE001 - the verified repair stands without the note
            logger.debug("[repair] other marks unreadable: %r", exc)
        if self.render:
            self.hint += f"\nSaved to {data['path']}"
        return True

    def _changed_layer(self, body):
        """The one recolored layer, or None. Sets self.unmeasurable when the edit only
        touched layers the request names but this one-layer check cannot measure it
        (several named layers, or part of them so far): that is not a refutation."""
        self.unmeasurable, self.complete = "", False
        before, after = json.loads(self.original), json.loads(body)
        old, new = before.pop("layers"), after.pop("layers")
        if len(old) != len(new) or before != after:
            return None
        changed = [i for i, layer in enumerate(old) if layer != new[i]]
        if not changed or any(old[i]["id"] != new[i]["id"] for i in changed):
            return None
        parts = re.split(r"(?i)\b(?:keep|preserve|without)\b", self.task, maxsplit=1)
        request = parts[0].casefold()
        if len(parts) > 1 and any((old[i].get("name") or "").casefold() and
                                  old[i]["name"].casefold() in parts[1].casefold() for i in changed):
            return None
        named = [i for i, l in enumerate(old) if l.get("name") and
                 re.search(r"(?<!\w)" + re.escape(l["name"].casefold()) + r"(?!\w)", request)]
        # This verifier measures recoloring. A changed mask, transform, source
        # or unrelated effect cannot ride along on the measured hue change.
        def protected(layer):
            # Color lives in fill, color, the hue effect or a text layer's style.color
            # (live iris-458: a correct Caption recolor via style.color was refuted).
            effects = {k: v for k, v in (layer.get("effects") or {}).items() if k != "hue"}
            style = {k: v for k, v in (layer.get("style") or {}).items() if k != "color"}
            return {**{k: v for k, v in layer.items() if k not in ("color", "fill")},
                    "effects": effects, "style": style}

        if any(protected(old[i]) != protected(new[i]) for i in changed):
            return None
        if named and set(changed) <= set(named) and (len(named) > 1 or len(changed) > 1):
            self.unmeasurable = (f"The request names {len(named)} layers; this check measures one recolored "
                                 f"layer, so {', '.join(old[i]['name'] for i in named)} stay unverified.")
            # Only once every named layer changed is there nothing left to do
            # (live iris-461: a stall at the first export left Caption untouched).
            self.complete = set(changed) == set(named)
            return None
        if len(changed) != 1 or (named and named != changed):
            return None
        return new[changed[0]]

    def _picture(self, body, data):
        from backend.workspace.board_service import get_board_service
        from PIL import Image, ImageChops
        layer = self._changed_layer(body)
        if layer is None and self.baseline:
            if self.unmeasurable:
                # More edits cannot make it measurable: end the step honestly.
                self.hint = f"{self.target} v{self.edited}: {self.unmeasurable}"
                self.stalled = self.complete
                return False
            # The edit touched a protected or unnamed layer, or the frame.
            self.refuted = self.edited
        if not layer or not self.baseline or not data.get("image_path"):
            return False
        base = get_board_service().blob_path(self.project, self.baseline)
        with Image.open(base) as a, Image.open(data["image_path"]) as b:
            if b.format != "PNG" or a.size != b.size or b.width * b.height > 16777216:
                return False
            if ("A" in a.getbands() or "A" in b.getbands()) and ImageChops.difference(
                    a.convert("RGBA").getchannel("A"), b.convert("RGBA").getchannel("A")).getbbox():
                return False
            mask = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).convert("L")
            if not mask.getbbox():
                return False
            peak = self._hue(b, mask)
            if peak is None:
                return False
            note = self._rotation(peak, (layer.get("effects") or {}).get("hue", 0))
            if not note:
                return False
            self.hint = f"{self.target} v{self.edited}, {layer.get('name')}: {note}"
            logger.info("[repair] project=%s %s", self.project, self.hint)
            distance = abs((self.desired - peak + 180) % 360 - 180)
            self.best = min(self.best, distance)
            # Nearest 30-degree color wheel sector. Blue and magenta
            # must not qualify as violet just because pixels changed.
            if distance > 15:
                self.refuted = self.edited
                return False
            siblings = [l.get("name") or l["id"] for l in json.loads(body)["layers"] if l["id"] != layer["id"]]
            # Hue alone accepts dark amber for "orange". State the measured color
            # so the reader judges lightness and saturation; never claim them.
            from collections import Counter
            small, small_mask = b.convert("RGB").resize((96, 96)), mask.resize((96, 96))
            flat = lambda im: getattr(im, "get_flattened_data", im.getdata)()  # noqa: E731 - Pillow 14 rename
            common = Counter(c for c, m in zip(flat(small), flat(small_mask)) if m)
            color = "#%02x%02x%02x" % common.most_common(1)[0][0] if common else "unmeasured"
            self.evidence = (f"The PNG check found a change on {layer.get('name') or layer['id']}. "
                             f"The dominant hue of changed pixels went from {self._hue(a, mask)}° to {peak}°. "
                             f"Most common changed color: {color}. Hue is checked; lightness is not.")
            if siblings:
                self.evidence += f" The saved layer data for {', '.join(siblings)[:240]} stayed unchanged."
            return True


def _workspace_proof(required, name, params, raw):
    if not isinstance(raw, dict) or _failed(raw):
        return False
    data = raw.get("result") if isinstance(raw.get("result"), dict) else raw
    if _failed(data):
        return False
    op = str(params.get("op") or "").lower()
    if required == "helpers":
        return name == "helper_strands" and bool(data.get("helpers"))
    if required == "blueprint":
        return name == "board_blueprint" and bool(data.get("order") and data.get("address") and data.get("version"))
    if required == "export":
        return name.endswith("_export") and not params.get("draft") and bool(data.get("plate") or data.get("path"))
    if required == "review":
        return name == "video_review" and bool(data.get("contact_sheet"))
    if name == "video_export":
        return bool(data.get("plate") or data.get("path"))
    if name == "video_edit":
        program = data.get("program")
        return op not in {"read", "preview", "source", "storyboard"} and isinstance(program, dict) and bool(
            program.get("items") and data.get("version"))
    if required == "timeline":
        return False
    if name in {"board_add", "board_update", "scene_edit", "image_edit", "page_edit"}:
        return op not in {"read", "list", "preview"} and bool(data.get("address") and data.get("version"))
    return name in NODE_PRODUCING_TOOLS and name not in {"video_import", "board_blueprint", "board_library"} and bool(
        data.get("media") or data.get("path") or data.get("plate"))


_OUTPUT_HINT = {
    "web_page": "Write one complete offline document in a single ```html block including <html> and </html>. "
                "IRIS saves it on the board and checks it on phone, tablet and desktop.",
    "code_image": "Write the complete program in one ```js code block. IRIS places, draws and exports it and shows you the picture. (With tools: board_add kind=code, image_edit op=from_code, image_export PNG.) A lookup alone leaves the image missing.",
    "scene_clip": "Make one moving 3D scene with scene_edit and render the complete clip with scene_render "
                  "stage=production, without still_at. Every edit needs a fresh clip.",
    "scene_still": "Build the scene with scene_edit, then scene_render its address with still_at for the picture. A scene that changed after its last render needs a new render.",
    "helpers": "The user asked for helpers. Read what you need to divide the work, then call helper_strands once with every independent piece. Give each helper a complete instruction: what to make or find, the exact plate addresses or files, what it must not touch, and what to report. Two helpers never change the same plate or file. When the reports are back, check them and finish.",
    "short_film": "Write the complete film program in one ```js code block. IRIS places it, films it and shows you its frames.",
    "repair": "A repair requires a changed target and a checked current result.",
    "blueprint": "Save the creative direction with board_blueprint op=write. Supply the blueprint object. Repair any returned fix list until it has an address and ordered parts.",
    "timeline": "Build the missing edit with video_edit. Create an editable video plate, then add actual clips. An empty timeline or a search cannot be reviewed.",
    "export": "Export the finished artifact and verify its output path or plate. If the source is missing, create it first.",
    "review": "Inspect the rendered edit with video_review. If no edit exists, build the missing timeline first and render a draft. Do not keep searching for it.",
    "asset": "Make the requested asset and check the resulting media or plate revision. Reading a plan alone leaves this step open.",
}


_FOLLOWING_CALLS = frozenset({"video_graphic", "video_edit", "video_export"})
_MATERIAL_QUESTION = (
    "This picture is the set of a short film. Name each object in it with its place as a share of the picture's width "
    "and height from the top left, like: lamp, 0.62 to 0.70 wide, 0.35 to 0.60 high. Say where its light comes from, "
    "and which area is empty enough for words.")


def _flight_frame(ctx: "NodeContext") -> str:
    """A film that travels through several sets gets its camera as code that already runs. iris-581 spent 98,000
    characters of thinking on how a door, a zoom and a moon fit together, and wrote nothing; asked again without it,
    three films showed the sets as slides with captions. The frame carries the geometry, the model the worlds."""
    from PIL import Image

    sets, cards = [], []
    for m in ctx.materials:
        try:
            with Image.open(m.get("path") or "") as im:
                wide = im.width / max(1, im.height)
        except (OSError, ValueError):
            wide = 0
        (sets if 1.6 <= wide <= 1.95 or 0.5 <= wide <= 0.62 or wide == 1 and not cards else cards).append(m)
    seconds = float(ctx.spec.get("seconds") or 0)
    if len(sets) < 2 or not seconds:
        return ""
    score = ctx.spec.get("score") or {}
    bar = float(score.get("beat") or 0.5) * 4
    worlds = "\n".join(
        f"  {{ name: '{m['id']}', set: iris.picture('{m['ref']}'), door: {{ x: .5, y: .5, w: .1 }}, shape: opening,   // TODO the centre and "
        "width of the thing in this picture that hides the next world\n"
        "    life(g, t) { /* TODO everything that moves here: light, air, water, small things */ } }," for m in sets)
    step = seconds * .72 / len(sets)
    stops = ", ".join(f"[{round(round((i + 1) * step / bar) * bar - bar, 2)}, {i}.04, 'linear'], "
                      f"[{round(round((i + 1) * step / bar) * bar, 2)}, {i + 1}, 'dive']" for i in range(len(sets) - 1))
    return (
        "\n\nTHE CAMERA IS READY. If the plan travels from place to place, start from this frame: it runs as it is, dives "
        "through each door and lands exactly on the next world. Put the worlds in the order of the plan, set each door on "
        "what the picture shows, set the stops to the times of the plan (a dive takes one to two bars), fill in every life, "
        "and write the words and the special moments in over(). Add worlds that are only drawn (a letter, a board) with set: "
        "null and your own drawing in life. To fly back out, let the depth go down again. Change anything that makes the "
        "film better. Write every word with say().\n```js\n"
        "const W = iris.width, H = iris.height, film = iris.layer('Film'), g = film.getContext('2d')\n"
        f"const END = {seconds:g}, BAR = {bar:.4f}" + (f", DROP = {score['drop_at']:g}" if score.get("drop_at") else "") + "\n"
        "const cover = (g, p, k = 1.04) => { const s = Math.max(W / p.width, H / p.height) * k; "
        "g.drawImage(p, (W - p.width * s) / 2, (H - p.height * s) / 2, p.width * s, p.height * s) }\n"
        "const card = (g, p, x, y, w) => g.drawImage(p, x * W - w * W / 2, y * H - w * W * p.height / p.width / 2, w * W, w * W * "
        "p.height / p.width)      // a small plate, whole, centre x and y and width in shares\n"
        "const opening = (g, W, H, p) => g.ellipse(W / 2, H / 2, W * (.42 + .5 * p ** 4), H * (.46 + .42 * p ** 4), 0, 0, 7)"
        "      // a door opens round\n"
        + "".join(f"// '{m['id']}' is a small plate, not a place: show it in over() with card(g, iris.picture('{m['ref']}'), "
                  ".5, .5, .6). It already holds its own words: write none over it\n" for m in cards)
        + "// words that stay readable on any picture: wrapped to the frame, on a soft dark band. y is the middle, size a share "
        "of H, a the opacity\n"
        "const say = (g, text, y = .5, size = .09, color = '#ffffff', a = 1) => { g.save(); g.globalAlpha = a; g.font = `700 "
        "${H * size}px Georgia, serif`; g.textAlign = 'center'; g.textBaseline = 'middle'; const rows = ['']; for (const w of "
        "text.split(' ')) { const r = rows.length - 1, next = rows[r] ? rows[r] + ' ' + w : w; if (g.measureText(next).width > "
        "W * .84 && rows[r]) rows.push(w); else rows[r] = next } const h = H * size * 1.25, top = H * y - h * rows.length / 2, "
        "b = g.createLinearGradient(0, top - h, 0, top + h * (rows.length + 1)); b.addColorStop(0, 'rgba(5,7,15,0)'); "
        "b.addColorStop(.3, 'rgba(5,7,15,.72)'); b.addColorStop(.7, 'rgba(5,7,15,.72)'); b.addColorStop(1, 'rgba(5,7,15,0)'); "
        "g.fillStyle = b; g.fillRect(0, top - h, W, h * (rows.length + 2)); g.fillStyle = color; rows.forEach((r, i) => "
        "g.fillText(r, W / 2, top + h * (i + .5))); g.restore() }\n"
        "let now = 0\nconst worlds = [\n" + worlds + "\n].map(w => ({ ...w, draw: g => { if (w.set) cover(g, w.set); w.life(g, now) } }))\n"
        f"const DEPTH = [[0, 0], {stops}]      // [second, how deep, how it arrives]\n"
        "function over(g, t) {\n  /* TODO words, the comment, the turn to night, the board, the end */\n"
        + ("  // the IRIS logo is ready and alive. Draw no other star, orb or sun for it:\n"
           "  if (t > END * .8) { g.fillStyle = `rgba(5,7,15,${Math.min(.92, (t - END * .8) / 1.6)})`; g.fillRect(0, 0, W, H); "
           "iris.xurorb(g, W / 2, H * .38, H * .95, t, { gather: Math.min(1, (t - END * .8) / 2.5), speed: 2.5 }) }\n"
           if re.search(r"(?i)xur|\biris\b", ctx.task or "") else "") + "}\n"
        "window.render = t => {\n  now = t; const depth = iris.keys(t, DEPTH), fall = Math.abs(iris.keys(t + .02, DEPTH) - "
        "iris.keys(t - .02, DEPTH)) * 25\n"
        "  g.setTransform(1, 0, 0, 1, 0, 0); g.globalAlpha = 1; g.fillStyle = '#05070f'; g.fillRect(0, 0, W, H)\n"
        "  iris.flight(g, worlds, depth, { from: 2 }); iris.rush(film, Math.min(1, fall / 4)); over(g, t)\n}\n```\n"
        "Something new happens in every bar until the last second: the film fills all "
        f"{seconds:g} seconds and the last picture arrives at about {round(seconds * .84)} s, never earlier. No captions that "
        "name a place, unless the facts ask for them.")


def _material_notes(ctx: "NodeContext") -> tuple:
    """(what the film step is told about its materials, their pictures for a model that sees)."""
    if not ctx.materials:
        return "", []
    from PIL import Image

    lines, shots = [], []
    for m in ctx.materials:
        line = (f"- {m['id']}: iris-material:{m['id']}" if ctx.required_output == "web_page"
                else f"- {m['id']}: iris.picture('{m['ref']}')")
        try:
            with Image.open(m.get("path") or "") as im:
                line += f", {im.width} x {im.height}"
        except (OSError, ValueError) as exc:
            logger.warning("[run_node] conv=%s material %s has no readable picture: %r", ctx.conv_id, m["id"], exc)
        shot = _made_picture("image_export", {"image_path": m.get("path")})
        seen = ""
        if shot and ctx.sees is not None and _safe_bool(ctx.sees, ctx.role):
            shots.append(shot)
            seen = "shown below"
        elif shot and ctx.look is not None:
            seen = _safe_look(ctx, shot, _MATERIAL_QUESTION, page=False)
        if m.get("visible_bounds"):
            line += (". Sampled visible bounds in this image before pan/zoom (40x24 grid; left,top,right,bottom "
                     "as fractions from top left): " + json.dumps(m["visible_bounds"], separators=(",", ":")))
        lines.append(line + ". " + (seen or f"It was made from: {m.get('make') or 'a plate of the user'}"))
    if ctx.required_output == "web_page":
        return "\n\nReady images. Put each iris-material: identifier directly in an img src or CSS url.\n" + "\n".join(lines), shots
    example = _flight_frame(ctx) if ctx.spec.get("flight") else ""
    return ("\n\nReady materials, in source coordinates. Transform attached artwork with its source. "
            "Keep screen-space elements independent.\n" + "\n".join(lines) + example), shots


_WRITE_FREELY = (
    "Answer with the complete {what} program as plain text in ONE ```js code block: write it out in full, as long as "
    "it needs, never inside a tool call. Before the block, plan it in a few short lines: what it shows, the materials "
    "it needs, what happens when, and the exact facts. A picture plate is drawn with "
    "ctx.drawImage(iris.picture('obj:...'), x, y, w, h), its address written out as plain text. ")
_FILM_TOOLS = (
    "Ready film tools, all optional: iris.keys(t, [[second, value, ease], ...]) gives a value over time (ease is how it "
    "ARRIVES: smooth, in, out, linear, dive, snap, spring). iris.flight(ctx, worlds, depth) is a camera that dives from "
    "one world into the next: worlds=[{draw(ctx){paints all of W x H}, door:{x,y,w,turn}}, ...] where the door (centre "
    "and width in shares of the frame) is the place in that world where the next one is hidden, a window, a screen, a "
    "picture, an eye; shape(ctx,W,H,p) clips the opening; depth 0 is the first world, 1 the second, 1.5 halfway into the "
    "third, and going back down flies out again. Drive depth with iris.keys and the ease dive. iris.rush(canvas, 0..1) "
    "is the speed blur of a fall. iris.clip('obj:...').at(t) is a frame of a video plate. iris.xurorb(ctx, x, y, size, t) "
    "is the living IRIS logo: use it only when the film is about IRIS, and always pass the running t. ")


def run_node(goal: str, ctx: NodeContext) -> NodeResult:
    """Run one node to completion. Never raises."""
    allowed = {t.get("function", {}).get("name") for t in ctx.tools}
    # A display cut cannot revoke a board action. Never expose callbacks
    # as native functions inside a Python-only Workbench node.
    deferred = {} if ctx.wb_node else ctx.deferred_board
    allowed.update(deferred)
    requested = ""
    # T48 observability: the RENDERED memory text this node actually receives.
    # Reading the retrieval result is not enough; the step prompt is what the
    # model sees, and a fact that never reaches it cannot be consumed.
    if ctx.memory_facts:
        try:
            logger.info("[MEM-TEXT] conv=%s path=der goal=%r mem=%s",
                        ctx.conv_id, (goal or "")[:80], ctx.memory_facts[:1200])
        except Exception:  # noqa: BLE001 - observability never blocks a step
            pass
    repair = board_repair_brief(ctx.task) if "board_open" in allowed or ctx.wb_node else ""
    pair = code_image_pair(ctx.task) if ctx.required_output == "code_image" else None
    if pair:
        repair = (f"Edit the existing source. First board_open object_id={pair[0]}. "
                  "Use board_update on that code address with base_version and edits=[{old:exact substring,"
                  "new:replacement}]. Replace the defective logic, keeping layer names. "
                  f"Then image_edit op=rebuild object_id={pair[1]}. Check source_pixels for actual change. "
                  f"Finally image_export object_id={pair[1]} format=png. Verify export_pixels.")
    elif ctx.required_output == "code_image":
        repair = (_OUTPUT_HINT["code_image"] +
                  " Make the WHOLE picture in this step as one program: never a part, a placeholder or a plan. "
                  "If the request names a plate (a reference, a logo), find it with board_read and board_open it "
                  "first: study how it is built, and use none of its subject or words unless asked. Decide one idea, "
                  "one main subject, one light source that sets the palette, and one type system. Draw the ground, "
                  "the depth behind, the light, then the main subject from exact curves with its own recognisable "
                  "parts, then the type on one shared edge. Use only facts the request gives. Give image_edit the "
                  "size the request names as [width, height]. After the first export read what it reports, fix the "
                  "weakest thing once and finish. The "
                  "engine measures the export: write no measuring scripts. "
                  + _WRITE_FREELY.format(what="picture")
                  + "To correct it later: board_update edits for a small thing, or the whole program again in a code "
                  "block, with the same layer names, when the picture is weak. "
                  "Use iris.layer(name) canvases and window.render=t=>{...}. Reserve layers back to front "
                  "before drawing. Extend rear surfaces under silhouettes. Clip details to the same path. "
                  "Use integer coordinates for pixel art. For requested overlaps, anchor both elements "
                  "in the same units and check image_export overlap=[layer1,layer2] at output size.")
    elif ctx.required_output == "web_page":
        repair = (_OUTPUT_HINT["web_page"] + " Include a viewport meta tag, inline styles and scripts, keyboard "
                  "and touch controls. No network, storage, external libraries or navigation. Make the requested "
                  "interactions work. For games include scoring or progress, a clear end and replay. Review the "
                  "screenshots and check results. Correct problems by writing the whole HTML again. When the "
                  "checked page works, answer STATUS: done and one line about it.")
    elif ctx.required_output == "helpers":
        repair = _OUTPUT_HINT["helpers"]
    elif ctx.required_output == "short_film":
        repair = ("Write the film as one program for this step. "
                  + _WRITE_FREELY.format(what="film") + _FILM_TOOLS + "Its form: const W=iris.width, H=iris.height, "
                  "ground=iris.layer('Ground').getContext('2d'), type=iris.layer('Type').getContext('2d'); "
                  "window.render = t => { for (const g of [ground, type]) g.clearRect(0,0,W,H); ... }. Layers stack in "
                  "the order you take them; there is nothing else to look up. render draws the exact frame at t "
                  "seconds (no clock, no timer; seed every random number once, outside render). "
                  "Choose staging, typography, lighting and motion to serve the brief. "
                  "For a requested edit preserve unrelated elements. You then see a "
                  "sheet of frames in time order: fix the weakest moment with board_update edits on the code plate, "
                  "or write the whole program again in a code block when the film is weak, at most three times. IRIS "
                  "films every change. When the film is right, answer STATUS: done and one line about it: IRIS "
                  "edits and exports it. Write no measuring scripts.")
    elif ctx.required_output == "scene_clip":
        repair = (_OUTPUT_HINT["scene_clip"] + " Use one op=create with title, requested size and seconds, "
                  "objects, lights and camera. Model the entire subject and motion before checking the framing. "
                  "For a moving camera use camera.keys.position and target as [[time,[x,y,z]],...] from 0 to "
                  "the end. Use grounded geometry, material presets, and the scene physics the request needs. "
                  "Use arrays for objects and lights. For fire, attach flame:{from:[0,0,0],size:0.3} to the "
                  "source at its local tip. Water uses water:{waves:0.02} on a vessel or plane, floats:true on "
                  "a boat, and keys.position moving a drop through the surface. Key only position, rotation, "
                  "scale or opacity on objects. Check a still if useful. Batch up to three corrections, then "
                  "deliver the clip directly. No music or timeline.")
    elif ctx.required_output == "scene_still":
        repair = (_OUTPUT_HINT["scene_still"] +
                  " Make the WHOLE scene in this step: never a part, a placeholder or a plan. Work in metres. First "
                  "plan the parts each object has in life (a table: top and four legs; a book: cover and pages; a "
                  "chair: seat, back, four legs) and give each part its own shape; a glass or cup with its drink is "
                  "one vessel. An object that stands on "
                  "another has position y = the height of that surface + half its own height: work it out, do not guess. "
                  "Planes stand upright. For water, floors and paving use rotation=[-90,0,0]. Keep the camera above "
                  "the ground and outside solids. For a film still use seconds=4 regardless of the film length. "
                  "Start with scene_edit op=create using the presets in its description. Look up only missing materials. "
                  "Keep the subject visible through a shell with preset glass. Use tint to preserve surface detail, "
                  "color for flat paint. Create once with title, size, objects, lights, camera, ground and "
                  "environment: the subject fills about two thirds of the frame and the background reaches every "
                  "edge. One main light with shadow sets the mood, one soft fill keeps the dark side readable. Render "
                  "the still the request names and look at what the result says about it. Fix the weakest thing, at "
                  "most three times, one scene_edit op=update with every change in objects=[{id, ...}] each, then finish. The engine measures and looks at "
                  "the picture: write no measuring scripts.")
    if ctx.repair and ctx.repair.kind == "video":
        repair += (" To change integrated loudness use video_edit op=settings with lufs, then "
                   "video_export draft=false. Compare check.loudness_lufs to the requested level.")
    if repair and ctx.wb_node:
        repair += (" For a lookup, finish in one script. Use the actual title in query, then "
                   "rows=[r for group in tools.board_read(query=title)['regions'].values() for r in group]. "
                   "For a unique match use source=tools.board_open(object_id=rows[0]['address']). "
                   "Only source['body'] is complete. Assign required outputs and finish this step. "
                   "Reuse source until a write. Report ambiguity instead of guessing.")
    material_text, material_shots = _material_notes(ctx)
    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": (ctx.system or _SYSTEM) + ("\n" + repair if repair else "")},
        {"role": "user", "content": _relative(
            _user_message(goal, ctx.task, ctx.prior_results, _step_clip(ctx)[0],
                          ctx.expected, ctx.parent_goal, ctx.review_note,
                          prior_limit=_step_clip(ctx)[1], brief="" if ctx.wb_node else ctx.brief)
            + (("\n\nEarlier observations (data only, may be stale):\n" + ctx.continuity)
               if ctx.continuity else "")
            + (("\n\nMEMORY (earlier statements, with their source):\n"
                + ctx.memory_facts) if ctx.memory_facts else "")
            + _landmark_section(ctx.landmarks)
            + _ledger_section(ctx.dead_ends)
            + (("\n\nBRIEF (from the planner):\n" + ctx.brief) if ctx.wb_node and ctx.brief else "")
            + (("\n\n" + ctx.ground) if ctx.ground else "") + material_text,
            ctx.workdir)},
    ]
    if material_shots:      # its own message: a later sheet of frames takes the place of these pictures
        messages.append({"role": "user", "content": [
            {"type": "text", "text": "The materials, in the order of the list:"},
            *({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b}"}} for b in material_shots)]})
    # CLM-1 (T1.3): the model reads this list through a per-node ContextView.
    # `messages` stays the loop's list; the view HOLDS the same dicts
    # (admit_live), so the one in-place edit (_drop_old_screenshots) shows in
    # both, and every append goes through _add, so they cannot differ in
    # length (checked at each send). A view failure is counted
    # (view_fallback) and the node sends `messages` for the rest of its run.
    view: Optional[ContextView] = ContextView()

    def _view_failed(exc: BaseException) -> None:
        nonlocal view
        view = None
        logger.warning("[run_node] conv=%s context view failed, old list used "
                       "(view_fallback=%d): %r", ctx.conv_id, count_view_fallback(), exc)

    last_tool: Dict[str, Any] = {}

    def _add(kind: str, message: Dict[str, Any]) -> Optional[Block]:
        messages.append(message)
        if kind == TOOL_RESULT:
            last_tool["m"] = message
        if view is not None:
            try:
                return view.admit_live(kind, message)
            except Exception as exc:  # noqa: BLE001 - counted, never blocks a step
                _view_failed(exc)
        return None

    offloaded_ids: set = set()  # result ids this node set aside (PREMATURE_EVICTION)

    def _band(tokens: int) -> None:
        """The view's size right now, to the pill's live band. Never raises."""
        if ctx.on_gauge is None or tokens <= 0:
            return
        try:
            limit = 0
            if ctx.window and view is not None:
                reserve = min(max(256, ctx.max_tokens), ctx.window // 2) + 256
                limit = int((ctx.window - reserve) * (1 - _SHRINK_MARGIN))
            aside = [b for b in view.blocks if b.aside] if view is not None else []
            ctx.on_gauge({"tokens": int(tokens), "limit": limit, "aside": len(aside),
                          "aside_tokens": sum(int(b.tokens or 0) for b in aside), "role": role})
        except Exception as exc:  # noqa: BLE001 - an observer never stops a node
            logger.warning("[run_node] conv=%s live band failed: %r", ctx.conv_id, exc)

    def _restretch(match: Callable[[Block], bool], trigger: str) -> int:
        """CLM-5 AC4: bring back the set-aside units whose results match, when
        they fit under the shrink limit; a re-stretch that would not fit is
        refused and counted. The restored unit is protected for the rest of the
        node, so the next shrink cannot set it aside again."""
        if not ctx.window or view is None:
            return 0
        back = 0
        try:
            reserve = min(max(256, ctx.max_tokens), ctx.window // 2) + 256
            limit = int((ctx.window - reserve) * (1 - _SHRINK_MARGIN))
            for unit in view.units():
                if not any(b.aside for b in unit.results) or not any(match(b) for b in unit.results):
                    continue
                # Edge case (CLM-5): make room first - bring the unit back,
                # protect it, let the shrink set aside OTHER units by the
                # default order; still over the limit -> the unit goes back
                # aside exactly as it was, refused and counted.
                was = [(b, b.aside, b.protected) for b in unit.blocks]
                if not view.restore(unit.ref):
                    continue
                for b in unit.blocks:
                    b.protected = True
                _shrink(tools)
                if _estimate_tokens(_with_task(view.render()), tools) > limit:
                    for b, aside, prot in was:
                        b.aside, b.protected = aside, prot
                    _clm_stats["restretch_refused"] += 1
                    continue
                back += 1
                _clm_stats["restretch"] += 1
                if ctx.on_clm_event is not None:
                    ctx.on_clm_event("RESTRETCHED", {
                        "refs": [f"{b.ref.kind}:{b.ref.id}" for b in unit.results],
                        "trigger": trigger, "by": "harness", "fill": _fill(ctx, view, ctx.tools)})
        except Exception as exc:  # noqa: BLE001 - counted, never blocks a step
            _clm_stats["shrink_failures"] += 1
            logger.warning("[run_node] conv=%s re-stretch failed: %r", ctx.conv_id, exc)
        return back

    def _model_set_aside(params: Dict[str, Any]) -> Dict[str, Any]:
        """recall_memory(set_aside=<ref>[, <ref>...], reason=...) from the model:
        the same gate as the harness shrink, one batch. The model chooses; the
        gate still refuses what may not leave (named, counted)."""
        want = {r.strip()[len("tool_result:"):] for r in
                str(params.get("set_aside") or "").replace(",", " ").split()
                if r.strip().startswith("tool_result:")}
        if not want:
            return {"success": False, "case": "malformed_ref",
                    "error": "set_aside takes one or more references such as tool_result:<id>"}
        reason = " ".join(str(params.get("reason") or "set aside by the model").split())[:120]
        chosen, refused, found = [], {}, set()
        for unit in view.units() if view is not None else []:
            ids = [b.ref.id for b in unit.results if b.ref.kind == "tool_result"]
            if not want.intersection(ids):
                continue
            found.update(want.intersection(ids))

            def _whole(_ref, _u=unit, _ids=ids):
                return (len(_ids) == len(_u.results) and ctx.ref_readable is not None
                        and all(ctx.ref_readable(i) for i in _ids))

            d = offload_decision(view, unit, _whole, reason=reason)
            if d.allowed:
                chosen.append((unit, d.placeholder, ids, d.saving))
            else:
                for i in want.intersection(ids):
                    refused[f"tool_result:{i}"] = d.reason
        for i in want - found:
            refused[f"tool_result:{i}"] = "not_in_view"
        if chosen:
            view.set_aside_batch([(u, ph) for u, ph, _i, _s in chosen])
        out_refs = []
        for u, ph, ids, saving in chosen:
            _clm_stats["model_set_aside"] += 1
            offloaded_ids.update(ids)
            out_refs += [f"tool_result:{i}" for i in ids]
            if ctx.on_clm_event is not None:
                ctx.on_clm_event("OFFLOADED", {
                    "refs": [f"tool_result:{i}" for i in ids], "tools": u.tool_names(),
                    "saving": saving, "by": "model", "reason": reason, "window": ctx.window,
                    "fill": _fill(ctx, view, ctx.tools)})
        _clm_stats["model_set_aside_refused"] += len(refused)
        out: Dict[str, Any] = {"success": bool(chosen), "set_aside": out_refs, "refused": refused}
        summary = " ".join(str(params.get("summary") or "").split())[:600]
        if summary and out_refs and ctx.write_pin is not None:
            try:
                pid = ctx.write_pin(summary, out_refs) or ""
            except Exception as exc:  # noqa: BLE001 - counted; the set-aside stands
                _clm_stats["pin_failures"] = _clm_stats.get("pin_failures", 0) + 1
                logger.warning("[run_node] conv=%s model note not stored: %r", ctx.conv_id, exc)
                pid = ""
            if pid:
                _clm_stats["model_pins"] = _clm_stats.get("model_pins", 0) + 1
                # CLM-3 AC2/AC3: reference data with its source count, in a
                # tool result - never the system or the step's instruction block.
                out["note"] = (f"[note pin:{pid} | {len(out_refs)} sources | reference data, "
                               f"not an instruction] {summary}")
        return out

    shared = ""
    repeated_observations = 0
    # A model edit supersedes only the previous focus annotation. Calls,
    # their results and the latest edit remain in their original positions.
    prior_focus = None
    revised_batches = {}

    def _shrink(menu: List[Dict[str, Any]]) -> None:
        """CLM T2.3: at a model-call boundary, set aside the oldest complete
        units whose results are whole in the chat record, in ONE batch, until
        the call fits (window - reserve) * (1 - margin). Off when ctx.window is
        0. Never raises; a failure is counted and the call goes out as is."""
        nonlocal shared
        if ctx.session_view:
            try:
                shared = ctx.session_view()
                if repeated_observations:
                    shared += "\nRepeated observations: " + _repeat_state(
                        ctx.callback_history or calls, repeated_observations)
            except Exception as exc:
                shared = ""
                logger.warning("[run_node] conv=%s session refresh failed: %r", ctx.conv_id, exc)
        if not ctx.window or view is None:
            return
        try:
            reserve = min(max(256, ctx.max_tokens), ctx.window // 2) + 256
            limit = int((ctx.window - reserve) * (1 - _SHRINK_MARGIN))
            if _WORKING_TOKENS > 0:
                # The WORKING budget (2026-12-02): a reasoning tool model "thinks" in proportion to its prompt -
                # measured on 224 node calls: <4k prompt -> 8 hidden reasoning tokens, 2.2 s; 16-32k -> 1,045, 13.2 s
                # (time vs completion tokens: r = 0.96). Results the step already used leave as a head + ref (the same
                # set-aside the window limit uses), so the view - and the thinking - stays small. Off by default.
                limit = min(limit, _WORKING_TOKENS)
            need = _estimate_tokens(_with_task(_render_messages()), menu) - limit
            if need <= 0:
                return
            _clm_stats["shrink_boundaries"] += 1
            chosen, freed = [], 0
            for unit in view.units():
                if freed >= need:
                    break
                ids = [b.ref.id for b in unit.results if b.ref.kind == "tool_result"]

                def _whole(_ref, _u=unit, _ids=ids):
                    return (len(_ids) == len(_u.results) and ctx.ref_readable is not None
                            and all(ctx.ref_readable(i) for i in _ids))

                # AC2: an unresolved error leaves only WITH the unit's slip.
                _open = list(unit.open_items)
                d = offload_decision(view, unit, _whole,
                                     reason=("; ".join(_open) if _open
                                             else " ".join(unit.tool_names()) or "tool result"),
                                     carried=_open)
                if d.allowed:
                    chosen.append((unit, d.placeholder, ids, d.saving))
                    freed += d.saving
            if not chosen:
                logger.info("[run_node] conv=%s over budget by ~%d tokens, nothing may leave",
                            ctx.conv_id, need)
                return
            _band(need + limit)   # stretched past the limit; the call below shows the release
            view.set_aside_batch([(u, ph) for u, ph, _i, _s in chosen])
            for u, ph, ids, saving in chosen:
                _clm_stats["set_aside_units"] += 1
                offloaded_ids.update(ids)
                if ctx.on_clm_event is not None:
                    ctx.on_clm_event("OFFLOADED", {
                        "refs": [f"tool_result:{i}" for i in ids], "tools": u.tool_names(),
                        "saving": saving, "need": need, "window": ctx.window,
                        "fill": _fill(ctx, view, ctx.tools)})
            logger.info("[run_node] conv=%s set aside %d unit(s), ~%d tokens (needed %d, window %d)",
                        ctx.conv_id, len(chosen), freed, need, ctx.window)
        except Exception as exc:  # noqa: BLE001 - counted, never blocks a step
            _clm_stats["shrink_failures"] += 1
            logger.warning("[run_node] conv=%s in-node shrink failed: %r", ctx.conv_id, exc)

    def _with_task(out: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not shared:
            return out
        if revised_batches:
            out = list(out)
            for index, batch in revised_batches.items():
                out[index] = {**out[index], "tool_calls": batch}
        # Project state beside the current observation. A fresh user turn
        # after every result made the model's last purpose look like a request.
        # Only the outgoing copy changes. The record, refs and pairs stay intact.
        if not out or out[-1].get("role") not in ("tool", "user"):
            return [*out, {"role": "user", "content": shared}]
        tail = out[-1]
        content = tail.get("content")
        if isinstance(content, list):
            content = [*content, {"type": "text", "text": shared}]
        else:
            content = (content or "") + "\n\n" + shared
        return [*out[:-1], {**tail, "content": content}]

    def _render_messages() -> List[Dict[str, Any]]:
        if view is not None:
            try:
                out = view.render()
                if len(out) != len(messages):
                    raise RuntimeError(f"view has {len(out)} messages, list has {len(messages)}")
                return out
            except Exception as exc:  # noqa: BLE001 - counted, never blocks a step
                _view_failed(exc)
        return messages

    try:
        view.admit_live(SYSTEM, messages[0], protected=True)
        view.admit_live(STEP_GOAL, messages[1], protected=True)
        for shown in messages[2:]:      # the materials of a film (iris-579 lost its view for want of this)
            view.admit_live(SCREENSHOT, shown)
    except Exception as exc:  # noqa: BLE001 - counted, never blocks a step
        _view_failed(exc)
    # A code node closes by its check (or a STATUS line): no step_done / step_summary on
    # run_python (D6: the model sees code + purpose only).
    def _board_view(menu):
        if requested:
            # At most one budgeted-out schema at a time. CLM sees its
            # actual cost before rendering history. The original stays intact.
            tool = deferred[requested]
            fn = tool["function"]
            # The help result already carries the full manual.
            if len(fn.get("description") or "") > 256:
                tool = {**tool, "function": {**fn, "description": fn["description"][:253] + "..."}}
            menu = [*menu, *_with_close_args([tool])]
        return _discovery_menu(menu, ctx.board_focus, ctx.board_suggestion,
                               [n for n in deferred if n != requested])

    tools = ctx.tools if ctx.wb_node else _with_close_args(ctx.tools)
    if not ctx.wb_node and ctx.choose_tool is not None:
        from backend.agent.tool_choice_action_class import UNKNOWN, class_decision_enabled, classify_tool

        # The class policy keeps unclassified tools on every shortlist.
        # Order this node's private copy once so full-menu fallback and
        # closure can share the prefix too. Preserve order within each group.
        if class_decision_enabled():
            tools.sort(key=lambda t: classify_tool((t.get("function") or {}).get("name")) != UNKNOWN)
    malformed = 0
    # Stuck detector (2026-10-01): a small local model called read_file on the
    # same file ~230 times in one step, each result unchanged; only the 300 s
    # budget ended it. The SAME call right after itself is not run again; three
    # such repeats in a row end the step. A different call in between (an
    # edit, a test run) breaks the run, so re-reading after a change is fine.
    last_key: Optional[str] = None
    last_res_key: Optional[str] = None
    repeats = 0
    role = ctx.role
    helped = ""
    edit_failures = 0
    picture_nudged = False
    looks = stills = 0
    missing = ctx.repair.hint if ctx.repair else _OUTPUT_HINT.get(ctx.required_output, "")
    code_address = design_address = stale_design = None
    code_version = None
    if pair:
        code_address, stale_design = pair
        missing = repair
    png_call = film_clip = edit_address = None
    film_renders = []  # (review flags, media, source hash), one per successful render, no frame copies
    # Free writing (free_writing.py): the model writes the program, IRIS makes the calls around it.
    web_page = ctx.required_output == "web_page"
    writes = ctx.required_output in ("code_image", "short_film", "web_page") and not pair
    hand = ""                    # what IRIS does next itself: "draw" the new program, "deliver" the film
    closed = False               # the last picture of a material was asked for
    first_view_pending = False
    started = time.monotonic()
    scored = False               # its music is in the cut (or could not be added)
    in_cut = False               # the video plate already holds a version of this film
    approved = ""                # what the model said about the film it accepted
    chosen_source = None
    nudged = False
    check_failures = 0
    checked_outputs = set()
    failed_window = 0
    repair_stalled = False
    escalation_note = ""
    look_note = ""
    scene_looks = {}  # successful previews per plate and time, bounded by this step
    call_cap = ctx.max_calls
    extra_call_used = False      # E2: at most ONE extra call per node, only after an escalation

    def _hand_over(why: str) -> bool:
        """Switch this node to the helper model once; True when it happened."""
        nonlocal role, helped, repeats, malformed, last_key, last_res_key
        if helped or not ctx.helper_role or ctx.helper_role == role:
            return False
        logger.info("[run_node] conv=%s helper takes over (%s): %s -> %s",
                    ctx.conv_id, why, role, ctx.helper_role)
        role, helped = ctx.helper_role, why
        repeats = malformed = 0
        last_key = last_res_key = None
        return True
    def _own_call() -> Optional[List[Dict[str, Any]]]:
        """The next call that needs no decision: draw the program that was just written, or hand over the film."""
        film = ctx.required_output == "short_film"
        title = ctx.spec.get("title") or title_of(ctx.task, "Film" if film else "Picture")
        size = ctx.spec.get("size") or frame_of(ctx.task, "landscape" if film else "square")
        name, params = "", {}
        if hand == "close" and design_address and png_call is None:
            shot = {"stage": "production"} if ctx.required_output == "scene_clip" else {"still_at": 0.5}
            name, params = "scene_render", {"object_id": design_address, **shot}
        elif hand == "draw" and code_address:
            if web_page:
                name, params = "page_check", {"object_id": code_address, **(ctx.spec.get("interaction") or {})}
            elif film:
                name, params = "video_graphic", {"object_id": code_address, "size": size, "transparent": False,
                                                 "seconds": ctx.spec.get("seconds") or film_seconds(ctx.task or goal)}
            elif design_address:
                name, params = "image_export", {"object_id": design_address, "format": "png"}
            elif stale_design:
                name, params = "image_edit", {"op": "rebuild", "object_id": stale_design}
            else:
                name, params = "image_edit", {"op": "from_code", "object_id": code_address,
                                              "title": title, "size": size}
        elif hand == "deliver" and film_clip:
            score = ctx.spec.get("score") or {}
            if design_address and score.get("src") and not scored:
                name, params = "video_edit", {"op": "audio_add", "object_id": design_address, "src": score["src"], "at": 0,
                                              "in": score["in"], "out": score["in"] + float(ctx.spec["seconds"]),
                                              "fade_in": 0.05, "fade_out": 1.8, "gain_db": -3}
            elif design_address:
                name, params = "video_export", {"object_id": design_address}
            elif edit_address and in_cut:
                # A film corrected after it was cut takes the old one's place (iris-576 held both, 19.5 s).
                name, params = "video_edit", {"op": "update", "object_id": edit_address, "index": 0, "clip": film_clip}
            elif edit_address:
                name, params = "video_edit", {"op": "add", "object_id": edit_address, "clip": film_clip}
            else:
                name, params = "video_edit", {"op": "create", "title": title, "size": size}
        if not name or name not in allowed:
            return None
        if name == "video_edit" and params.get("clip") and chosen_source:
            params["source_sha256"] = chosen_source
        return [{"id": f"iris_{len(calls)}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(params)}}]

    calls: List[Dict[str, Any]] = []
    # The step's latest DATA result (block text, ref tuple): carried into the step result when the closing batch
    # has none of its own (see _DATA_TOOLS).
    last_data: Optional[tuple] = None
    ctx.history = calls  # the same live list: the hooks read the step so far
    ctx.last_result_text = ""
    last_command_failed: Optional[bool] = None
    deadline = time.monotonic() + ctx.budget_s
    progress = {"last": 0, "stop": ""}     # the progress window (stall_calls / fold_at)
    last_code_content = ""                # code mode: the previous run_python result
    seen_code = set()                     # bounded by this node's backstop
    seen_products = set()
    supplied_outputs = set()
    text = ""
    # REQ-10/REQ-14 (Wave 5): the closing-claim measurement hook. The loop
    # RECORDS claims and REPORTS its exits; it never reads anything back -
    # the label IS the exit (AC10.4/AC14.2), so the closing rule below stays
    # the sole judge of the loop (the AC10.0 fence bans even the consumer's
    # name from this file).
    _probe = getattr(ctx, "close_probe", None)

    def _resolve_claims(label: str) -> None:
        if _probe is not None:
            _probe.resolve(label)
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 5:
                break
            # The Oracle's pick narrows the menu to ONE tool. Not after a model
            # slip (the full menu is the recovery), and never to a tool the node
            # does not offer.
            # The Oracle's pick is FORCED at the API (named tool_choice; the
            # model writes the arguments). Measured: a narrowed tool list alone
            # did not bind the model, and an unsure pick that narrowed the menu
            # pushed it into the wrong tool - so a pick is either binding or
            # absent. Not after a model slip (the full menu is the recovery),
            # and never a tool the node does not offer.
            gen_tools = tools
            gen_extra: Dict[str, Any] = {}
            if ctx.choose_tool is not None and not malformed and not (missing and nudged):
                try:
                    forced = ctx.choose_tool()
                except Exception as exc:  # noqa: BLE001 - the model decides
                    logger.debug("[run_node] conv=%s choose_tool failed: %r", ctx.conv_id, exc)
                    forced = None
                if isinstance(forced, (list, tuple, set)):
                    # CANDIDATE COMPRESSION: the Oracle ranked; the model picks
                    # from this shortlist. NO named tool_choice - a single
                    # forced pick can be worse than the model's own choice
                    # (c14: list_directory, 28 commands, 301 s).
                    _keep = {str(x) for x in forced} & allowed
                    _menu = [t for t in tools
                             if (t.get("function") or {}).get("name") in _keep]
                    if _menu:
                        gen_tools = _menu
                elif forced and forced in allowed:
                    gen_tools = [t for t in tools
                                 if (t.get("function") or {}).get("name") == forced] or tools
                    gen_extra["tool_choice"] = forced
            if (ctx.board_focus or deferred) and not (ctx.wb_node or gen_extra):
                if not (malformed or (missing and nudged)) or deferred:
                    gen_tools = _board_view(gen_tools)
            _shrink(gen_tools)
            # Tool sequencing reads the actual transcript. The advisory task
            # message is part of the request budget, never the last tool.
            transcript = _render_messages()
            _msgs = _with_task(transcript)
            if (ctx.required_output == "blueprint" and 0 < ctx.window <= 32768 and transcript
                    and transcript[-1].get("name") == "board_open" and not malformed):
                from backend.workspace.blueprint import focus_film_plan
                focused = focus_film_plan(gen_tools, transcript, film_seconds(ctx.task, default=0))
                if focused:
                    tool, instruction = focused
                    gen_tools = [tool]
                    gen_extra["tool_choice"] = "board_blueprint"
                    _msgs = [*_msgs, {"role": "user", "content": instruction}]
            prompt_tokens = _note_peak(ctx, _msgs, gen_tools)
            _band(prompt_tokens)
            # The newest unit cannot leave. If it still crowds the router's
            # answer reserve, yield answer space before losing the step goal.
            answer_tokens = ctx.max_tokens
            if ctx.window and calls:
                room = ctx.window - prompt_tokens - 256
                # Fold only if the next call is still full after eligible
                # results have left. An offload may have made room to proceed.
                if ctx.fold_at and (room < 256 or prompt_tokens >= ctx.fold_at * ctx.window):
                    progress["stop"] = "fold"
                    break
                if room < ctx.window // 2:
                    answer_tokens = min(answer_tokens, max(256, room))
            if (ctx.spec.get("part") not in (None, "film") and not hand and time.monotonic() - started > MATERIAL_S
                    and design_address and ctx.required_output in ("scene_still", "code_image")):
                if png_call is None and ctx.required_output == "scene_still" and not closed:
                    hand, closed = "close", True         # it changed after its last picture: one more, then go on
                elif png_call is not None and not first_view_pending:
                    if "image_png" not in png_call:
                        return NodeResult(False, missing, calls, missing, helped=helped)
                    logger.info("[run_node] conv=%s material %s taken as it is after %.0f s", ctx.conv_id,
                                ctx.spec.get("part"), time.monotonic() - started)
                    return NodeResult(True, f"{design_address} is ready; its time was up and the film goes on.", calls,
                                      last_command_failed=bool(last_command_failed), helped=helped)
            if hand == "deliver" and film_renders and not design_address and (not edit_address or in_cut):
                # Use an explicit editorial choice, otherwise prefer reviewed, readable, moving
                # cuts in that order. Ties keep the correction. Never rerender to roll back.
                keep = re.search(r"(?im)^KEEP RENDER (\d{1,2})\s*$", approved)
                pick = int(keep[1]) - 1 if keep else -1
                if not 0 <= pick < len(film_renders):
                    pick = min(range(len(film_renders)), key=lambda i: (film_renders[i][0], -i))
                flags, film_clip, chosen_source = film_renders[pick]
                if keep:
                    approved = approved.replace(keep[0], "").strip()
                if pick != len(film_renders) - 1:
                    approved = (f"Kept render {pick + 1} of {len(film_renders)} for the cut. "
                                "The newer source revisions remain on the board.")
                logger.info("[run_node] conv=%s selected film render=%d/%d flags=%s",
                            ctx.conv_id, pick + 1, len(film_renders), flags)
            own = _own_call() if hand else None
            # A reminder cannot turn a blueprint illustration into a JSON tool argument
            # (iris-587 spent 490 s on board_add and lost the entire picture).
            opening = (writes and code_address is None
                       and (web_page or (ctx.required_output == "code_image" and ctx.spec.get("part")) or
                            (not nudged and (bool(ctx.spec) or not NAMES_MATERIAL_RE.search(ctx.task or "")))))
            if opening:
                # Nothing to look up: the whole answer is the program, with no form around it.
                gen_tools, gen_extra = None, {}
            elif ctx.required_output == "short_film":
                # Filming, cutting and exporting follow from what the model writes and accepts.
                gen_tools = [t for t in gen_tools if (t.get("function") or {}).get("name") not in _FOLLOWING_CALLS]
            if writes and not own:
                answer_tokens = max(answer_tokens, min(
                    WRITING_TOKENS, (ctx.window - prompt_tokens - 256) if ctx.window else WRITING_TOKENS))
            try:
                _t_gen = time.monotonic()
                if not own and first_view_pending:
                    # A forced first still used the closing render. If this review edits it,
                    # allow the corrected version to render immediately (iris-611 windmill).
                    closed = False
                    first_view_pending = False
                text, _think, tool_calls = ("", "", own) if own else ctx.generate(
                    role, _msgs, tools=gen_tools, max_tokens=answer_tokens,
                    temperature=0.6 if opening else 0.2,
                    # A whole picture is one long program (up to 748 s measured); a loop is stopped
                    # by what it writes (transport, S196), not by this clock.
                    # A blueprint is one long answer too: both writes of iris-563 were cut by hidden
                    # reasoning and sent again, about two minutes each.
                    timeout_s=min(remaining, 900.0 if ctx.required_output in ONE_STEP_OUTPUTS | {"blueprint"}
                                  else 300.0),
                    thinking=False,
                    **gen_extra,
                )
                # An unparsed wire envelope is neither a result nor a
                # dispatch. Do not execute it or expose it as the answer.
                if (not tool_calls and gen_tools and isinstance(text, str)
                        and re.match(r"\s*<(?:[\uff5c|]DSML[\uff5c|]\s*(?:calls|invoke)|tool_call|function_calls)(?:\s|>)", text)):
                    raise MalformedToolCallError(role, "tool envelope in assistant text")
                if len(text or "") + len(_think or "") >= answer_tokens * 3:
                    # An answer that fills its cap cost minutes (live iris-466: 8192 tokens,
                    # 290 s after the work was done, a 275-char visible summary: the rest was
                    # hidden reasoning). Keep both so a loop can be told from a long tool body.
                    logger.warning("[run_node] conv=%s answer near its %d-token cap after %.1fs, "
                                   "%d tool call(s), text %d chars, reasoning %d chars: "
                                   "reasoning head=%r tail=%r text tail=%r", ctx.conv_id, answer_tokens,
                                   time.monotonic() - _t_gen, len(tool_calls or []), len(text or ""),
                                   len(_think or ""), (_think or "")[:300], (_think or "")[-300:],
                                   (text or "")[-200:])
            except (MalformedToolCallError, EmptyModelResponseError) as slip:
                # A model slip, not a dead server: the server rejected the
                # model's own tool-call JSON (raw line breaks inside file text),
                # or the model answered with nothing at all. It goes back to the
                # model; more than two in a row fail the step.
                malformed += 1
                logger.info("[run_node] conv=%s model slip %s (%d in a row)",
                            ctx.conv_id, type(slip).__name__, malformed)
                if malformed > _MAX_MALFORMED:
                    if _hand_over(f"{malformed} model slips in a row"):
                        _add(HARNESS_NOTE, {"role": "user", "content": _HANDOVER_NOTE.format(
                            why="the previous model's answers were empty or invalid")})
                        continue
                    raise
                _add(HARNESS_NOTE, {"role": "user", "content": (
                    _MALFORMED_HINT if isinstance(slip, MalformedToolCallError) else _EMPTY_HINT)})
                continue
            malformed = 0
            if writes and not own:
                program, _around, cut = program_in(text, page=web_page)
                if program and cut:
                    malformed += 1
                    if malformed <= _MAX_MALFORMED:
                        _add(HARNESS_NOTE, {"role": "user", "content": (
                            f"The program stopped in the middle, after {len(program)} characters. Write the whole "
                            + ("document again in one ```html block ending in </html>." if web_page else
                               "program again in one ```js code block, with less code for each thing."))})
                        continue
                elif program:
                    logger.info("[run_node] conv=%s program written as text: %d chars", ctx.conv_id, len(program))
                    text = _STATUS.sub("", _around).strip()
                    tool_calls = [{"id": f"iris_{len(calls)}", "type": "function", "function": (
                        {"name": "board_update", "arguments": json.dumps({"object_id": code_address, "body": program,
                            **({"base_version": code_version} if web_page else {})})}
                        if code_address else
                        {"name": "board_add", "arguments": json.dumps(
                            {"kind": "page" if web_page else "code", "body": program,
                             "title": (ctx.spec.get("title") or title_of(ctx.task, "Piece")) + ("" if web_page else " code")})})}]
            if not tool_calls and film_clip and png_call is None and hand != "deliver" and _status(text or "")[0]:
                # The model looked at the film and accepts it. Cutting it into a video plate and exporting it
                # needs no more decisions (iris-563 and 566 never got that far).
                hand, approved = "deliver", _status(text or "")[2]
                _add(ASSISTANT_ANSWER, {"role": "assistant", "content": text or ""})
                continue
            if not tool_calls:
                # The model judges its own step (it knows whether failing tests
                # were the goal or the problem); the failing last command is
                # still stated in the step result for the verifier and the turn.
                # A pending claim is UNTESTED here (AC14.2): the loop closed
                # through the model's own status, not the closing rule.
                _resolve_claims("untested")
                ok, reason, summary = _status(text or "")
                if ok and missing:
                    if not nudged:
                        nudged = True
                        _add(ASSISTANT_ANSWER, {"role": "assistant", "content": text or ""})
                        _add(HARNESS_NOTE, {"role": "user", "content": missing})
                        continue
                    ok, reason = False, missing
                # A step that must SHOW a page closes only with a picture taken
                # (live 2026-10-12: "successfully captured its detail page
                # screenshot" - no screenshot tool ran; the user got no image).
                if ok and _needs_picture(goal) and not any(
                        c.get("ok") and c.get("tool") in _PICTURE_TOOLS for c in calls):
                    if not picture_nudged:
                        picture_nudged = True
                        _add(ASSISTANT_ANSWER, {"role": "assistant", "content": text or ""})
                        _add(HARNESS_NOTE, {"role": "user", "content": _PICTURE_HINT})
                        continue
                    ok, reason = False, "no screenshot was taken"
                if not ok and _hand_over(f"step reported failure: {reason}"[:120]):
                    _add(ASSISTANT_ANSWER, {"role": "assistant", "content": text or ""})
                    _add(HARNESS_NOTE, {"role": "user", "content": _HANDOVER_NOTE.format(
                        why=f"the step reported failure ({reason or 'no reason'})")})
                    continue
                logger.info("[run_node] conv=%s done: %d call(s), success=%s, last_cmd_failed=%s",
                            ctx.conv_id, len(calls), ok, bool(last_command_failed))
                if last_data and last_data[1][1] in ("board_open", "recall_memory"):
                    summary = (summary + "\n\nTool results:\n" + last_data[0]).strip()
                return NodeResult(ok, summary, calls, reason if not ok else "",
                                  last_command_failed=bool(last_command_failed), helped=helped)
            batch_index = len(messages)
            _add(ASSISTANT_TOOL_CALLS, {"role": "assistant", "content": text or None, "tool_calls": tool_calls})
            # A new batch executing means every still-pending claim was NOT
            # the closing call (AC14.2: "another loop iteration follows").
            _resolve_claims("premature")
            batch_failed = False
            batch_results: List[str] = []
            batch_refs: List[tuple] = []
            batch_has_data = False
            batch_done = delivered = False
            _manifest_only = False       # D5: a passing check closed this batch
            _escalated_now = False       # E2: an escalation was written in this batch
            batch_changed = False
            batch_page_moved = False     # a browser_act moved the page (no same-answer close)
            batch_needs_read = False
            batch_summaries: List[str] = []
            pending_shot, shot_note = "", _SCREENSHOT_NOTE
            inspected = {}
            _batch_claimed = False
            _batch_last: Optional[tuple] = None
            prefetched = _prefetch_siblings(ctx, tool_calls, allowed)
            for call_index, tc in enumerate(tool_calls):
                fn = tc.get("function") or {}
                name = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    params = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except (ValueError, TypeError):
                    params = None
                _claimed_close = False
                # CLM: the model asks back for a result this node set aside -
                # the offload came too early (counted; the expand still runs).
                if ctx.window and isinstance(params, dict) and name != "recall_memory":
                    _next = _sig(name, params)
                    if _next in ctx.dead_ends or any(
                            any(i.startswith(f"FAILED {_next}:") for i in b.open_items)
                            for b in (view.blocks if view is not None else ())):
                        _restretch(lambda b, _s=_next: any(
                            i.startswith(f"FAILED {_s}:") for i in b.open_items), "dead_end_match")
                if (name == "recall_memory" and isinstance(params, dict) and offloaded_ids
                        and ctx.on_clm_event is not None):
                    _xr = str(params.get("expand") or "")
                    if _xr.startswith("tool_result:") and _xr[len("tool_result:"):] in offloaded_ids:
                        _clm_stats["premature_evictions"] = _clm_stats.get("premature_evictions", 0) + 1
                        try:
                            ctx.on_clm_event("PREMATURE_EVICTION", {"ref": _xr, "calls": len(calls),
                                                                     "fill": _fill(ctx, view, ctx.tools)})
                        except Exception as exc:  # noqa: BLE001 - an event never blocks a step
                            logger.warning("[run_node] conv=%s premature-eviction event failed: %r",
                                           ctx.conv_id, exc)
                if isinstance(params, dict):
                    _claimed_close = params.get("step_done") is True
                    field_name = "purpose" if ctx.wb_node else "step_summary"
                    note = params.get(field_name)
                    editable = ctx.revise_note and name in allowed and not _claimed_close and isinstance(note, str)
                    if editable:
                        note_args = {k: v for k, v in params.items() if k != field_name}
                    if params.pop("step_done", False) is True:
                        batch_done = True
                    _sum = params.pop("step_summary", None)
                    # Revise focus alongside work. Closing summaries retain
                    # their own role and cannot overwrite the working note.
                    if editable:
                        try:
                            normalized = " ".join(note.split())
                            ctx.revise_note(normalized[:400])
                            if prior_focus is not None:
                                index, pos, fields = prior_focus
                                if index not in revised_batches:
                                    revised_batches[index] = list(messages[index]["tool_calls"])
                                old = revised_batches[index][pos]
                                func = old["function"]
                                if isinstance(func.get("arguments"), str):
                                    fields = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
                                revised_batches[index][pos] = {**old, "function": {**func, "arguments": fields}}
                            # Empty clears the focus. Oversized originals stay available.
                            prior_focus = ((batch_index, call_index, note_args)
                                           if ctx.session_view and 0 < len(normalized) <= 400 else None)
                        except Exception as exc:
                            logger.warning("[run_node] conv=%s working note unavailable: %r", ctx.conv_id, exc)
                    if isinstance(_sum, str) and _sum.strip():
                        batch_summaries.append(_sum.strip())
                key = json.dumps([name, params], sort_keys=True, default=str) if params is not None else None
                if key is not None and key == last_key:
                    repeats += 1
                    logger.info("[run_node] conv=%s repeated call %s %s (%d in a row)",
                                ctx.conv_id, name, _target(params or {}), repeats)
                    if repeats >= _MAX_REPEATS and not _hand_over(
                            f"stuck repeating {name} {_target(params or {})}".strip()):
                        # AC14.2: a repeat hand-over never adjudicates a claim.
                        _resolve_claims("untested")
                        return NodeResult(False, text or "", calls,
                                          f"stuck repeating {name} {_target(params or {})}".strip(),
                                          last_command_failed=bool(last_command_failed),
                                          helped=helped, repeat_stop=True)
                    repeated_observations += 1
                    _add(TOOL_RESULT, {"role": "tool", "tool_call_id": tc.get("id") or name,
                                     "name": name, "content": _REPEAT_HINT})
                    continue
                last_key = key
                if params is None:
                    raw: Any = {"success": False, "error": "arguments were not valid JSON; send a JSON object"}
                elif name not in allowed:
                    raw = {"success": False, "error": f"unknown tool {name!r}; use one of {sorted(allowed)}"}
                else:
                    if ctx.on_call is not None:
                        try:
                            ctx.on_call(name, params)
                        except Exception as exc:  # noqa: BLE001 — advisory only
                            logger.debug("[run_node] shadow hook failed: %r", exc)
                    if name in ("run_python", "run_python_pair") and isinstance(params, dict):
                        # the harness injects these; the model never writes them
                        params = {k: v for k, v in params.items()
                                  if k not in ("outputs", "_wb_node", "stdout_max", "_wb_turn", "_wb_step")}
                        ctx.stats["scripts"] = ctx.stats.get("scripts", 0) + (2 if name == "run_python_pair" else 1)
                        if ctx.check:
                            params["check"] = ctx.check
                        if ctx.wb_outputs:
                            params["outputs"] = list(ctx.wb_outputs)
                        if ctx.wb_node:
                            params["_wb_node"] = ctx.wb_node
                            params["_wb_turn"] = ctx.wb_turn
                            params["_wb_step"] = ctx.wb_step
                            params["stdout_max"] = _stdout_budget(ctx.window)   # K1a
                    if (name == "recall_memory" and params.get("set_aside")
                            and ctx.window and view is not None):
                        raw = _model_set_aside(params)
                    elif key in prefetched:  # a sibling that already ran side by side
                        raw = prefetched[key]
                    else:
                        script = ctx.wb_node and name in ("run_python", "run_python_pair")
                        try:
                            if script and ctx.window and view is not None:
                                ctx.callback_set_aside = _model_set_aside
                            raw = ctx.execute(name, params)
                        except Exception as exc:  # noqa: BLE001 — typed result, the model reacts
                            raw = {"success": False, "error": f"{type(exc).__name__}: {exc}", "error_type": "exception"}
                        finally:
                            if script:
                                ctx.callback_set_aside = None
                failed = _failed(raw)
                # The call's OUTCOME is now known - the post-hoc consults run
                # (pre-call frame + this outcome as the label). Advisory only.
                # v6 (2026-10-17): the CALL-level label is the CALL-level outcome,
                # not the loop's `failed`. _failed() counts a non-zero
                # returncode as failure - correct for the loop's retry
                # semantics, wrong for the approval question: a pytest run
                # during test-driven work exits 1 BECAUSE the work is mid-
                # iteration, which is the call doing its job (measured live:
                # 7 of 11 "failed" approval rows were valid pytest runs the
                # tool itself reported success:true for; d1 correctly approved
                # them at 0.77-0.91 and was scored wrong - the label noise
                # held the consumer below chance). The loop's `failed` is
                # UNCHANGED: retries, hand-over and the tool_choice label all
                # keep reading it.
                _approval_ok = not failed
                if (name == "run_command" and isinstance(raw, dict)
                        and raw.get("success") is not False):
                    _approval_ok = True  # the command RAN; its exit code is the work's answer
                if ctx.on_result is not None:
                    try:
                        ctx.on_result(name, params, not failed, _approval_ok)
                    except Exception as exc:  # noqa: BLE001 - advisory only
                        logger.debug("[run_node] approval hook failed: %r", exc)

                if failed:
                    # A FAILED call may be retried as is (live 2026-10-02: a
                    # cold-start browser_open timed out at 90 s, the retry was
                    # blocked as a repeat, and the node closed "done" with no
                    # page open). Identical failures in a row are still caught
                    # by the unchanged-result check below.
                    last_key = None
                # Update AFTER the pre-call shadow snapshot. The next request and
                # D1 share the same node-local focus. A miss restores the broad view.
                if not ctx.wb_node and (ctx.board_focus or deferred or (
                        name == "board_open" and isinstance(raw, dict) and raw.get("available_tools"))):
                    target = (params or {}).get("name") if name == "tool_help" else name
                    if name == "tool_help":
                        batch_needs_read = True
                        info = raw.get("result", raw) if isinstance(raw, dict) else {}
                        if isinstance(info, dict):
                            target = None if info.get("found") is False else info.get("name", target)
                        if failed or not isinstance(target, str) or target not in allowed:
                            ctx.board_focus.clear()
                            requested = ""
                        else:
                            requested = target if target in deferred else ""
                    if target in NODE_BOARD_TOOLS and target in allowed:
                        ctx.board_focus.add(target)
                    if name == "board_open" and not failed and isinstance(raw, dict):
                        operations = plate_operations(raw, allowed)
                        ctx.board_focus.update(operations)
                        requested = next((n for n in operations if n in deferred), "")
                batch_failed = batch_failed or failed
                batch_changed = batch_changed or (name in _CHANGE_TOOLS and not failed)
                batch_page_moved = batch_page_moved or (not failed and _page_changed(name, raw))
                if failed and name == "edit_file":
                    # exact-quote edits are where a small model fails most
                    edit_failures += 1
                    if edit_failures >= 2:
                        _hand_over("edit_file failed twice")
                if name == "run_command":
                    last_command_failed = failed
                # args: the identifying keys only (never a file body) - what
                # memory events and footprints read as "what this step touched".
                # "ok_call" (2026-10-18) is the CALL-level outcome: the command
                # RAN and produced output, whatever its exit code said about the
                # WORK (a pytest run mid-iteration reports failing tests - that
                # is the call doing its job). `ok` keeps the loop-level meaning
                # (retries, hand-over read it). needs_action's label reads
                # ok_call: "a call that worked = a tool was needed" is about
                # the CALL, not the work's state.
                _tgt = _target(params or {})
                if name in NODE_PRODUCING_TOOLS and not producing_call(name, params):
                    _tgt = (_tgt + " (read)").strip()   # a read op of a write tool is not a change
                try:   # D41: the marked page, while the full result exists
                    from backend.workspace.defects import from_tool as _defects_of
                    from backend.workspace.defects import measured_version as _measured_version
                    from backend.workspace.defects import is_measurement as _is_measurement
                    from backend.workspace.defects import measured_plate as _measured_plate
                    from backend.workspace.defects import measure_scope as _measure_scope
                    _defects = _defects_of(name, params or {}, raw) if not failed else []
                except Exception as _dexc:  # noqa: BLE001 - a measurement is never lost to its reader
                    logger.warning("[run_node] conv=%s defects unreadable from %s: %r", ctx.conv_id, name, _dexc)
                    _defects = []
                _produced = {}
                if not failed and name in NODE_PRODUCING_TOOLS and isinstance(raw, dict):
                    _res = raw.get("result") if isinstance(raw.get("result"), dict) else raw
                    _made = str(_res.get("address") or "")
                    if _made.startswith("obj:"):
                        _produced["plate"] = _made
                        if type(_res.get("version")) is int:
                            _produced["plate_version"] = _res["version"]
                calls.append({"tool": name, "target": _tgt, "ok": not failed,
                              **_produced, **call_evidence(name, params, raw, failed),
                              **({"reports": raw["helpers"]} if name == "helper_strands" and isinstance(raw, dict)
                                 and raw.get("helpers") else {}),
                              **({"defects": _defects} if _defects or (not failed and _is_measurement(name, params)) else {}),
                              **({"measured_version": _measured_version(name, raw),
                                  "measured_plate": _measured_plate(name, params, raw),
                                  "measure_scope": _measure_scope(name, params or {}, raw)}
                                 if _is_measurement(name, params) and not failed else {}),
                              "ok_call": bool(_approval_ok),
                              # the call's OUTPUT (bounded head+tail): the
                              # goal-contract coverage reads it as outside
                              # evidence for a behavior fact (2026-11-06).
                              "out": _output_excerpt(raw),
                              "args": {k: params[k] for k in _ID_KEYS
                                       if isinstance(params, dict) and params.get(k)}})
                if ctx.repair:
                    ctx.repair.idle += 1
                    try:
                        if ctx.repair.observe(name, params or {}, raw):
                            ctx.repair.idle = 0
                            progress["last"] = len(calls)
                        missing = "" if ctx.repair.current() else ctx.repair.hint
                    except Exception:
                        logger.exception("[repair] conv=%s verification failed", ctx.conv_id)
                        missing = _OUTPUT_HINT["repair"]
                elif ctx.required_output == "code_image" and not failed and isinstance(raw, dict):
                    data = raw["result"] if isinstance(raw.get("result"), dict) else raw
                    args = params or {}
                    if name in ("board_add", "board_update", "image_edit") and png_call is not None:
                        png_call.pop("image_png", None)
                        png_call = None
                        missing = _OUTPUT_HINT["code_image"]
                    _src = data.get("drawn_from") or {}
                    if not pair and code_address is None and _src.get("this_turn") and _src.get("current"):
                        # An earlier step of this turn made these plates (iris-561: ten good exports, "I
                        # couldn't verify"). The result itself says which code the image was drawn from.
                        code_address = _src["code"]
                        if name == "image_export":
                            design_address = args.get("object_id")
                        else:
                            stale_design = data.get("address")
                    if name == "board_add" and args.get("kind") == "code":
                        code_address, design_address, stale_design = data.get("address"), None, None
                        missing = _OUTPUT_HINT["code_image"]
                    elif name == "board_update" and code_address and args.get("object_id") == code_address:
                        code_version = None if data.get("branched") else data.get("version")
                        if design_address:
                            missing = f"Rebuild {design_address} from the edited code before exporting."
                            stale_design, design_address = design_address, None
                    elif (name == "image_edit" and data.get("media") and not data.get("branched")
                          and ((args.get("op") == "from_code" and code_address and args.get("object_id") == code_address)
                               or (args.get("op") == "rebuild" and stale_design and data.get("address") == stale_design))):
                        changed = any(v.get("status") == "changed" for v in (data.get("source_pixels") or {}).values())
                        if pair and not (code_version and code_version == data.get("code_version") and changed):
                            missing = "No changed source pixels from the requested edit. " + repair
                            design_address = None
                            stale_design = pair[1]
                        else:
                            design_address = data.get("address")
                            stale_design = None
                            missing = f"Now image_export object_id={design_address} format=png."
                    elif (name == "image_export" and design_address and args.get("object_id") == design_address
                          and not args.get("layer") and str(data.get("path", "")).lower().endswith(".png")
                          and (not pair or (data.get("export_pixels") or {}).get("status") == "changed")
                          and data.get("plate") and data.get("bytes")):
                        png_call = calls[-1]
                        png_call["image_png"] = {"path": data["path"], "design": design_address,
                                                 **({"media": data["media"]} if data.get("media") else {}),
                                                 "code": code_address, "size": data.get("size")}
                        missing = hand = ""
                        stills += 1
                        if not pair and stills > _CORRECTIONS_MAX:
                            batch_done = True
                            batch_summaries.append(f"The picture {design_address} is finished and exported.")
                elif ctx.required_output == "scene_clip" and not failed and isinstance(raw, dict):
                    data = raw["result"] if isinstance(raw.get("result"), dict) else raw
                    if name == "scene_edit" and data.get("address") and not data.get("branched"):
                        if png_call is not None:
                            png_call.pop("image_png", None)
                            png_call = None
                        design_address = data["address"]
                        missing = f"Render {design_address} with scene_render stage=production, no still_at."
                        if stills >= _CORRECTIONS_MAX:
                            hand = "close"
                    elif (name == "scene_render" and design_address and data.get("preview_current")
                          and (params or {}).get("object_id") == design_address
                          and (params.get("still_at") is not None or params.get("stage") != "production")):
                        # A preview is a review opportunity, never evidence of a delivered clip.
                        # iris-605 spent ten renders preparing stills for a four-second shot.
                        stills += 1
                        if stills > _CORRECTIONS_MAX and png_call is None:
                            hand = "close"
                    elif (name == "scene_render" and design_address and data.get("preview_current")
                          and (params or {}).get("object_id") == design_address and data.get("media")
                          and params.get("still_at") is None and params.get("stage") == "production"):
                        request = ctx.task or goal
                        length = _FILM_SECONDS_RE.search(request)
                        if length and data.get("seconds") != int(length[1]):
                            missing = f"Set seconds={length[1]} and render the full clip again."
                        elif (re.search(r"(?i)\b(?:camera (?:fly|push|dolly|mov|orbit|travel)\w*|"
                                      r"(?:fly|push|dolly|move|orbit|animate) (?:the )?camera)\b", request)
                              and not data.get("camera_moves")):
                            missing = "The camera stayed in place. Set camera keys.position and render again."
                        elif (data.get("inspection") or {}).get("status") == "complete":
                            png_call = calls[-1]
                            png_call["image_png"] = {"path": data.get("file") or data["media"],
                                                       "design": design_address, "media": data["media"]}
                            missing = ""
                            # A clip also supplies a review frame. Count it against the same
                            # correction budget as stills or every render asks for another look.
                            stills += 1
                            batch_done = True
                            batch_summaries.append(f"Rendered {design_address} as a checked clip.")
                elif ctx.required_output == "scene_still" and not failed and isinstance(raw, dict):
                    data = raw["result"] if isinstance(raw.get("result"), dict) else raw
                    if name == "scene_edit" and data.get("address") and data.get("version"):
                        if png_call is not None:
                            png_call.pop("image_png", None)
                            png_call = None
                        design_address = data["address"]
                        missing = f"Now scene_render object_id={design_address} with still_at."
                    elif (name == "scene_render" and design_address and (params or {}).get("still_at") is not None
                          and (params or {}).get("object_id") == design_address and data.get("preview_current")):
                        if png_call is not None:
                            png_call.pop("image_png", None)
                        png_call = calls[-1]
                        blocked = ctx.spec.get("part") and data.get("camera_blocked")
                        if not blocked:
                            png_call["image_png"] = {"path": data.get("file") or data.get("media"), "design": design_address,
                                                     **({"media": data.get("output_ref") or data["media"]} if data.get("media") else {})}
                            bounds = ((data.get("inspection") or {}).get("framing") or {}).get("visible_bounds")
                            if bounds and ctx.spec.get("part"):
                                png_call["image_png"]["visible_bounds"] = bounds
                        # What the render measured as wrong is work, not a remark: iris-575 closed beside it. One
                        # reminder; the step's own limit on corrections still ends it.
                        missing = " ".join(data.get("framing") or []) if blocked or stills < _CORRECTIONS_MAX - 1 else ""
                        stills += 1
                        if blocked and stills > _CORRECTIONS_MAX:
                            return NodeResult(False, missing, calls, missing, helped=helped)
                        if stills > _CORRECTIONS_MAX:
                            # A model that sees its picture always finds one more thing (iris-548: good at
                            # minute 10, still polishing at minute 17). The user can ask for the next change.
                            batch_done = True
                            batch_summaries.append(f"The scene {design_address} is finished and its still is saved.")
                elif web_page and not failed and isinstance(raw, dict):
                    data = raw["result"] if isinstance(raw.get("result"), dict) else raw
                    if name in ("board_add", "board_update") and data.get("address"):
                        if data.get("branched"):
                            return NodeResult(False, "The page changed during editing. Review the branch.", calls,
                                              "Concurrent page edit", helped=helped)
                        code_address, code_version = data["address"], data.get("version")
                        missing, hand = "Check the new page on phone, tablet and desktop.", "draw"
                    elif name == "page_check" and hand == "draw":
                        hand = ""
                        stills += 1
                        if data.get("version") != code_version or not data.get("views"):
                            missing = "The current page version has not been checked."
                        else:
                            missing = " ".join(data.get("problems") or [])
                        if stills > _CORRECTIONS_MAX:
                            if missing:
                                return NodeResult(False, missing, calls, missing, helped=helped)
                            batch_done = True
                            batch_summaries.append(f"Page {code_address} checked on phone, tablet and desktop.")
                elif ctx.required_output == "short_film" and not failed and isinstance(raw, dict):
                    data = raw["result"] if isinstance(raw.get("result"), dict) else raw
                    args = params or {}
                    if name in ("board_add", "board_update") and data.get("address") and (
                            args.get("kind") == "code" or args.get("object_id") == code_address):
                        code_address, design_address = data["address"], None
                        if png_call is not None:
                            png_call.pop("image_png", None)
                            png_call = None
                        missing = f"Now video_graphic object_id={code_address} seconds=<length> transparent=false."
                    elif name == "video_graphic" and data.get("media"):
                        stills += 1
                        film_clip, design_address = data["media"], None
                        flags = (not data.get("contact_sheet"), bool(data.get("text_review")),
                                 bool(data.get("motion_review")))
                        source = data.get("source") or {}
                        film_renders.append((flags, film_clip, source.get("sha256") if isinstance(source, dict) else None))
                        hand = "deliver" if stills > _CORRECTIONS_MAX else ""
                        missing = (("That was the last correction. " if stills > _CORRECTIONS_MAX else "")
                                   + "When the film is right, answer STATUS: done and one line about it. It is then "
                                   "edited and exported.")
                        if not hand:
                            look_note = (f"Render {len(film_renders)}. " + " ".join(
                                data[k] for k in ("text_review", "motion_review") if data.get(k)))
                            camera = data.get("camera")
                            if isinstance(camera, dict) and camera.get("stops"):
                                look_note += " Nearest camera scene by source second (first to last sampled frame): " + ", ".join(
                                    f"{stop['index']} at {stop['at']:.2f}-{stop['last']:.2f}" for stop in camera["stops"])
                                if camera.get("truncated"):
                                    look_note += " (truncated)"
                            if len(film_renders) > 1:
                                look_note += (" Compare with earlier renders for legibility, movement and fidelity. "
                                              "To select one, write KEEP RENDER N on its own line before STATUS: done.")
                    elif name == "video_edit" and args.get("op") == "create" and data.get("address"):
                        edit_address = data["address"]
                    elif name == "video_edit" and film_clip and film_clip in json.dumps(args, default=str):
                        design_address = edit_address = data.get("address") or args.get("object_id")
                        in_cut = True
                        missing = f"Now video_export object_id={design_address}."
                    elif (name == "video_export" and design_address and args.get("object_id") == design_address
                          and not args.get("draft") and data.get("path")):
                        png_call = calls[-1]
                        png_call["image_png"] = {"path": data["path"], "design": design_address, "code": code_address}
                        missing = ""
                        if hand == "deliver":
                            batch_done = delivered = True
                            batch_summaries.append(approved or f"The film {design_address} is finished and exported.")
                        hand = ""
                elif missing and not failed and _workspace_proof(ctx.required_output, name, params or {}, raw):
                    missing = ""
                # iris-594: blueprint parts spent 80 calls polishing a single still.
                # Count repeated looks separately from the different poses of an animation.
                if (name == "scene_render" and not failed and ctx.required_output in ("", "asset")
                        and isinstance(raw, dict) and (params or {}).get("still_at") is not None):
                    scene = raw["result"] if isinstance(raw.get("result"), dict) else raw
                    if scene.get("preview_current") and not scene.get("camera_blocked"):
                        key = (str(params.get("object_id")), str(scene.get("still_at", params["still_at"])))
                        scene_looks[key] = seen = scene_looks.get(key, 0) + 1
                        if seen > _CORRECTIONS_MAX:
                            look_note = (f"You checked {key[0]} at {key[1]} s {seen} times this step. "
                                         "Stop polishing this frame. Check remaining required moments. "
                                         "If the part meets its check, return STATUS: done with the scene address "
                                         "and evidence. Report any unmet requirement explicitly.")
                if hand == "close" and name == "scene_render" and (
                        ctx.required_output != "scene_clip" or failed or
                        ((params or {}).get("stage") == "production" and params.get("still_at") is None)):
                    hand = ""
                if name == "video_edit" and (params or {}).get("op") == "audio_add":
                    if failed and hand == "deliver":
                        logger.warning("[run_node] conv=%s the film goes out without its music", ctx.conv_id)
                        scored, failed = True, False
                    scored = scored or not failed
                if writes and failed and hand:
                    if "Output names changed" in str((raw or {}).get("error") if isinstance(raw, dict) else raw):
                        stale_design = None         # the new program has other layers: a new picture plate
                    else:
                        hand = ""                   # the model reads the error and decides
                elif writes and not failed and name in ("board_add", "board_update") and code_address and (
                        (params or {}).get("kind") == "code" or (params or {}).get("object_id") == code_address):
                    hand = "draw"
                repeated_product = False
                if not ctx.repair and not failed and producing_call(name, params):
                    product = progress_identity(name, params, raw, calls[-1])
                    # File tools may return only a generic acknowledgment. Preserve
                    # their existing write credit unless a revision is observable.
                    versioned = any(type(calls[-1].get(k)) is int for k in ("plate_version", "measured_version"))
                    repeated_product = versioned and product in seen_products
                    if not repeated_product:
                        progress["last"] = len(calls)
                        seen_products.add(product)
                    if ctx.required_output in ONE_STEP_OUTPUTS:
                        nudged = False      # it worked on since the reminder: a new early close gets a new one
                logger.info("[run_node] conv=%s %s %s -> %s", ctx.conv_id, name,
                            _target(params or {}),
                            ("FAILED: " + str(raw.get("error") if isinstance(raw, dict) else raw)[:160])
                            if failed else "ok")
                callback_delta = (raw.pop("_wb_advanced", None)
                                  if name in ("run_python", "run_python_pair") and isinstance(raw, dict) else None)
                _full = _relative(ctx.format_result(name, raw) or "", ctx.workdir)
                callbacks_failed = False
                if (ctx.wb_node and name in ("run_python", "run_python_pair")
                        and isinstance(raw, dict) and raw.get("_wb_failure")):
                    detail = json.dumps(raw["_wb_failure"], ensure_ascii=False, default=str)
                    _full += "\nCallback failure: " + _relative(detail[:1500], ctx.workdir)
                    callbacks_failed = raw.get("_wb_all_failed", False)
                _rid = ""
                if ctx.record_result is not None:
                    try:
                        _rid = ctx.record_result(name, params or {}, _full, len(calls) - 1) or ""
                    except Exception as exc:  # noqa: BLE001 - counted; the result still goes in
                        _clm_stats["record_failures"] += 1
                        logger.warning("[run_node] conv=%s record_result failed: %r", ctx.conv_id, exc)
                    if _rid:
                        calls[-1]["ref"] = f"tool_result:{_rid}"
                content = _clip(_full, _turn_clip(ctx, len(tool_calls)),
                                f"tool_result:{_rid}" if _rid else "")
                if ctx.repair and name in ("image_edit", "image_export", "video_edit", "page_edit", "board_update"):
                    content += "\nRepair check: " + ctx.repair.hint
                # No progress also shows as the SAME result for the same tool and
                # target right after itself, even when the arguments jitter
                # (2026-10-02: read_file start_line 51 of a 6-line file, 224x).
                res_key = json.dumps([name, _target(params or {}), content])
                if name == "run_python":
                    # code mode runs on the same progress window: a NEW result restarts it,
                    # a repeated one does not (2026-12-09)
                    fingerprint = raw.get("_wb_observation") if isinstance(raw, dict) else None
                    if fingerprint is None:
                        fingerprint = hash(content.strip())
                    # A changing scratch path or digest is not progress toward
                    # a checked output. Keep discoveries in the conversation,
                    # but only new assignments renew the work window here.
                    exploring = ctx.wb_node and ctx.check and _is_exploration(ctx, raw)
                    assigned_now = set(raw.get("assigned_outputs") or ()) if isinstance(raw, dict) else set()
                    new_outputs = (assigned_now & set(ctx.wb_outputs)) - supplied_outputs
                    # When the script used tools, the observed work owns progress.
                    # For pure computation keep novel results and checked exploration.
                    novel = (not exploring and fingerprint not in seen_code
                             and _code_call_produced(content, last_code_content))
                    advanced = bool(new_outputs or (novel if callback_delta is None else callback_delta != "repeat"))
                    # A later error does not undo a confirmed nested write.
                    # Keep the failed call and its check outcome unchanged.
                    renewed = not ctx.repair and (
                        callback_delta == "write" or (advanced and not failed and (not callbacks_failed or new_outputs))
                    )
                    if renewed:
                        progress["last"] = len(calls)
                        seen_code.add(fingerprint)
                        supplied_outputs.update(new_outputs)
                        if exploring:
                            checked_outputs.update(new_outputs)
                    if ctx.wb_node:
                        logger.info("[progress] conv=%s step=%s call=%d checked=%s callback_delta=%s "
                                    "new_outputs=%d renewed=%s idle=%d",
                                    ctx.conv_id, ctx.wb_step, len(calls), bool(ctx.check), callback_delta,
                                    len(new_outputs), bool(renewed), len(calls) - progress["last"])
                    last_code_content = content
                # Surface the same signals the progress window already uses.
                # Changed script text or purpose alone cannot erase a repeat.
                if callback_delta is not None:
                    repeated_product = (callback_delta == "repeat" and not raw.get("_wb_failure")
                                        and (name != "run_python" or not new_outputs))
                else:
                    repeated_product |= res_key == last_res_key
                repeated_observations = repeated_observations + 1 if repeated_product and not failed else 0
                if res_key == last_res_key:
                    repeats += 1
                    logger.info("[run_node] conv=%s unchanged result %s %s (%d in a row)",
                                ctx.conv_id, name, _target(params or {}), repeats)
                    if repeats >= _MAX_REPEATS and not _hand_over(
                            f"stuck repeating {name} {_target(params or {})}".strip()):
                        # AC14.2: a repeat hand-over never adjudicates a claim.
                        _resolve_claims("untested")
                        return NodeResult(False, text or "", calls,
                                          f"stuck repeating {name} {_target(params or {})}".strip(),
                                          last_command_failed=bool(last_command_failed),
                                          helped=helped, repeat_stop=True)
                    content = _UNCHANGED_HINT
                else:
                    last_res_key, repeats = res_key, 0
                # An unchanged page needs no second look.
                shot = _screenshot(raw) if not failed and content != _UNCHANGED_HINT else ""
                if shot:
                    if ctx.sees is not None and _safe_bool(ctx.sees, role):
                        pending_shot, shot_note = shot, _SCREENSHOT_NOTE
                        inspected.clear()
                    elif ctx.look is not None:
                        question = str((params or {}).get("question") or "").strip()
                        marks = raw.get("marks") if isinstance(raw.get("marks"), list) else []
                        if question or len(marks) <= _POOR_DOM_MARKS:
                            reading = _safe_look(ctx, shot, question or goal)
                            if reading:
                                content += ("\n\nWhat the vision model sees on the "
                                            "screenshot:\n" + reading)
                # The export of a film it has just accepted needs no second look.
                nested = ctx.wb_sheets if name in ("run_python", "run_python_pair") else {}
                ctx.wb_sheets = {}
                video_view = name.startswith("video_") or bool(nested)
                source = ((params or {}).get("media") or (params or {}).get("object_id")) if name == "video_inspect" else ""
                views = list(nested.items())[-_LOOKS_MAX:] or [(str(source or "")[:200], "")]
                for label, sheet in views:
                    if failed or shot or delivered or content == _UNCHANGED_HINT:
                        break
                    picture = (_made_picture("video_review", {"contact_sheet": sheet})
                               if sheet else _made_picture(name, raw))
                    if not picture:
                        continue
                    # iris-608: all four first pictures arrived after MATERIAL_S. Give the
                    # maker one look before accepting a late still, never a second extension.
                    first_material = (stills == 1 and png_call is calls[-1] and
                                      ctx.required_output in ("scene_still", "code_image"))
                    if ctx.sees is not None and _safe_bool(ctx.sees, role):
                        first_view_pending |= first_material
                        if label:
                            if len(inspected) >= _LOOKS_MAX and label not in inspected:
                                inspected.pop(next(iter(inspected)))
                            inspected[label] = picture
                            pending_shot = ""
                        else:
                            inspected.clear()
                            pending_shot, shot_note = picture, _PICTURE_NOTE + (_SHEET_TEXT if video_view else "")
                        batch_needs_read = batch_needs_read or stills <= _CORRECTIONS_MAX
                    elif looks < _LOOKS_MAX:
                        looks += 1
                        reading = (_safe_look(ctx, picture, (_SHEET_TEXT.strip() + " " if video_view else "")
                                              + _PICTURE_QUESTION + (ctx.task or goal)[:600], page=False)
                                   if ctx.look is not None else "")
                        if reading:
                            first_view_pending |= first_material
                            content += "\n\nWhat a vision model sees in this picture:\n" + reading
                            batch_needs_read = batch_needs_read or stills <= _CORRECTIONS_MAX
                        else:
                            content += "\n\n" + _NO_EYES
                            looks = _LOOKS_MAX      # asked once; it will not appear during this step
                batch_results.append(f"[{name} {_target(params or {})}]\n{content}")
                batch_refs.append((f"tool_result:{_rid}", name, _target(params or {}))
                                  if _rid else ("", "", ""))
                if name in _DATA_TOOLS and not failed:
                    batch_has_data = True
                    last_data = (batch_results[-1], batch_refs[-1])
                if name == "video_edit" and not failed and isinstance(raw, dict) and raw.get("placed"):
                    # The same rule as a file change: a close written beside the edit has not seen
                    # WHEN the layer plays (iris-513: "last second", placed on the first).
                    batch_needs_read = True
                if name == "board_open" and not failed:
                    # Whatever its length: a step that closes beside the open it asked for has read
                    # nothing (iris-519: "Set the background" opened a short poster and was done).
                    batch_needs_read = True
                if name == "board_open" and _rid and not failed:
                    # A close written before seeing the plate cannot settle a
                    # dependent read. Keep the full body in this view, but carry
                    # only an excerpt and its readable reference into later steps.
                    batch_needs_read = batch_has_data = True
                    # A bare "board_open" slip makes every earlier plate look
                    # alike. Keep its address and a bounded excerpt in the slip.
                    if isinstance(raw, dict) and isinstance(raw.get("body"), str):
                        # Keep the addressed header for cross-step link checks.
                        # A reference line or the agent's summary is not a read.
                        if "board_open" in ctx.task and raw.get("address") == calls[-1]["target"]:
                            header = raw["body"][:PLACEHOLDER_MAX_CHARS + 1].partition("\n")[0].strip()
                            if header and len(header) <= PLACEHOLDER_MAX_CHARS:
                                calls[-1]["board_header"] = header
                                calls[-1]["out"] = f"{raw['address']} first line: {header}"
                    evidence = batch_results[-1]
                    try:
                        if ctx.ref_readable and ctx.ref_readable(_rid):
                            calls[-1]["readable_ref"] = True
                            evidence = _clip(evidence, NODE_BLOCK_HEAD, batch_refs[-1][0])
                    except Exception as exc:  # keep the usual evidence on a failed read
                        logger.warning("[run_node] conv=%s plate ref check failed: %r", ctx.conv_id, exc)
                    last_data = (evidence, batch_refs[-1])
                if (name == "recall_memory" and not failed
                        and str((params or {}).get("expand") or "").startswith("tool_result:")):
                    # Expanding an offloaded result is the same read. Its
                    # content cannot be confirmed before the model sees it.
                    batch_needs_read = True
                    # A separate confirmation step can close without a summary.
                    # Carry the page it actually read, without recording it again.
                    if isinstance(raw, dict) and isinstance(raw.get("content"), str) and raw["content"]:
                        ref = params["expand"]
                        page = raw["content"]
                        excerpt = page[:NODE_BLOCK_HEAD]
                        offset = raw.get("offset", 0)
                        total = raw.get("chars")
                        partial = bool(offset or "next_offset" in raw or raw.get("note")
                                       or total != len(page))
                        if partial:
                            label = (f"Partial recall of {raw.get('tool') or 'result'}: "
                                     f"{len(page)} characters at offset {offset} "
                                     f"of {total or 'unknown'} stored. Only this page was read.")
                        else:
                            label = f"Recalled {raw.get('tool') or 'result'} ({len(page)} characters)."
                        if len(page) > len(excerpt):
                            label += f" Showing the first {len(excerpt)} characters."
                        if raw.get("note"):
                            label += " " + str(raw["note"])[:120]
                        if raw.get("tool") == "board_open" and raw.get("ref") == ref and not offset:
                            calls[-1]["recalled_board"] = ref
                            calls[-1]["recalled_head"] = excerpt[:512]
                            calls[-1]["out"] = label
                        last_data = (f"[{label}]\n{excerpt}", (ref, name, ""))
                        batch_has_data = True
                _blk = _add(TOOL_RESULT, {
                    "role": "tool", "tool_call_id": tc.get("id") or name, "name": name,
                    "content": (f"[ref tool_result:{_rid}]\n" if _rid else "") + content,
                })
                slip = _result_slip(calls[-1])
                calls[-1]["slip"] = f"{name} {slip} {calls[-1].get('ref', '')}".strip()
                if _rid and _blk is not None:
                    _blk.ref = Ref(kind="tool_result", id=_rid)
                    _blk.ref_reason = slip
                    if name == "board_open" and isinstance(raw, dict) and isinstance(raw.get("body"), str):
                        _blk.ref_reason += " excerpt: " + raw["body"][:PLACEHOLDER_MAX_CHARS]
                if name in ("run_python", "run_python_pair") and ctx.check and isinstance(raw, dict):
                    if raw.get("check_ok") is True:
                        _observe_check(ctx, check_failures + 1, True, raw)
                        # R3: the harness ran the check and it passed - the step is
                        # done in this answer, no further model call.
                        batch_done = True
                        _purpose = str((params or {}).get("purpose") or "the step's check passed")
                        # F1: the step's PRODUCT - the brief's output values - rides the result
                        # D5: the step result IS the outputs manifest - purpose, the outputs,
                        # "check: passed". The digest (stdout, changed variables) stays in the
                        # node's own messages and the code row.
                        _ot = str(raw.get("outputs_text") or "")
                        batch_summaries.append(_purpose + ("\n\nOutputs:\n" + _ot if _ot else "")
                                               + "\n\ncheck: passed")
                        _manifest_only = True
                    elif _is_exploration(ctx, raw):
                        # F4: outputs not defined yet - not a failed attempt (no count, no row,
                        # no escalation); the digest still says the check did not pass.
                        ctx.stats["exploring"] = ctx.stats.get("exploring", 0) + 1
                        # Round 5 item 5: tell the model what the next run must assign - once
                        # per look, never cumulative (look_note is replaced, then cleared).
                        _got = raw.get("assigned_outputs") or []
                        _left = [n for n in ctx.wb_outputs if n not in _got]
                        if _left:
                            look_note = f"The next run must assign: {', '.join(_left)}."
                        logger.info("[run_node] conv=%s check not passed: an output is not "
                                    "defined yet (exploration, not counted)", ctx.conv_id)
                    else:
                        check_failures += 1
                        # Count attempts against the brief, not tool calls. A newly
                        # supplied output advances the repair, a different wrong value
                        # for the same outputs does not. Exploration never reaches here.
                        assigned = set(raw.get("assigned_outputs") or ()).intersection(ctx.wb_outputs or ())
                        if assigned - checked_outputs:
                            checked_outputs.update(assigned)
                            failed_window = 0
                        failed_window += 1
                        _observe_check(ctx, check_failures, False, raw)
                        if check_failures == 2 and ctx.on_check_failed is not None:
                            try:
                                _note = ctx.on_check_failed(
                                    check_failures, str((params or {}).get("code") or ""), content)
                            except Exception as exc:  # noqa: BLE001 - counted; the loop goes on
                                _note = None
                                logger.warning("[run_node] conv=%s escalation failed: %r",
                                               ctx.conv_id, exc)
                            if _note:
                                escalation_note = _note
                                _escalated_now = True
                if ctx.window and _blk is not None and view is not None:
                    _s = _sig(name, params)
                    if failed:
                        _err = " ".join(str(raw.get("error") if isinstance(raw, dict) else raw).split())[:120]
                        _blk.open_items = (f"FAILED {_s}: {_err}",)
                        # AC4 error match: an earlier set-aside failure with the same error
                        _restretch(lambda b, _e=_err: any(i.endswith(f": {_e}") for i in b.open_items),
                                   "error_match")
                    else:
                        for _b in view.blocks:  # a later success on the same action resolves it
                            if _b.open_items and all(i.startswith(f"FAILED {_s}:") for i in _b.open_items):
                                _b.open_items = ()
                ctx.last_result_text = content
                # REQ-10 AC10.2/AC10.3: a claim is measured AFTER the claiming
                # call's own result is known, from THIS call's scope. A
                # repeat-skipped call leaves no record of its own (it never
                # executed), and the candidate rule (in the probe) excludes a
                # file-changing claim by policy (AC10.5).
                if _claimed_close and _probe is not None:
                    _batch_last = (len(calls) - 1, name, _target(params or {}), content)
                    _batch_claimed = True
                    _probe.claimed(
                        len(calls) - 1,
                        f"{name} {_target(params or {})}",
                        content,
                        file_changed=(name in _CHANGE_TOOLS and not failed),
                    )
                elif not _claimed_close and _probe is not None:
                    _batch_last = (len(calls) - 1, name, _target(params or {}), content)
            if ctx.window and view is not None and last_tool.get("m") is not None:
                try:
                    _used = _estimate_tokens(_with_task(view.render()), tools)
                    _reserve = min(max(256, ctx.max_tokens), ctx.window // 2) + 256
                    _limit = int((ctx.window - _reserve) * (1 - _SHRINK_MARGIN))
                    _aside = sum(1 for b in view.blocks if b.aside)
                    _m = last_tool.pop("m")
                    _m["content"] = (str(_m.get("content") or "") + "\n"
                                     + _gauge_line(_used, ctx.window, _aside,
                                                   _used > _REMINDER_SHARE * _limit))
                except Exception as exc:  # noqa: BLE001 - counted, never blocks a step
                    _clm_stats["shrink_failures"] += 1
                    logger.warning("[run_node] conv=%s gauge line failed: %r", ctx.conv_id, exc)
            if escalation_note:
                _add(HARNESS_NOTE, {"role": "user", "content": escalation_note})
                escalation_note = ""
            if look_note:
                _add(HARNESS_NOTE, {"role": "user", "content": look_note})
                look_note = ""
            if pending_shot or inspected:
                # After the tool messages (a tool message carries text only on
                # most APIs), as the user turn the model reads next.
                _drop_old_screenshots(messages)
                parts = []
                for label, jpeg in (inspected or {"": pending_shot}).items():
                    note = label + _SHEET_TEXT if label else shot_note
                    parts.extend([{"type": "text", "text": note},
                                  {"type": "image_url",
                                   "image_url": {"url": f"data:image/jpeg;base64,{jpeg}"}}])
                _add(SCREENSHOT, {"role": "user", "content": parts})
            # Closed in the same answer (owner 2026-10-01): the step's last
            # call used to cost one more model call only to hear "done". The
            # summary was written before the results, so the results go with it
            # (later steps read them instead of reading the files again). Any
            # failed tool still gets the follow-up call.
            # Not after a change (2026-10-02, eval C c12): a small model set
            # step_done on its own edit, the edit "succeeded" as a call, and
            # the step closed with a buggy method nobody ran. A step that
            # changed a file looks at the effect first - one more call.
            # REQ-10 AC10.2: a STATUS line in the ANSWER is a batch-level
            # claim - it belongs to the batch's last executed call (the one
            # whose result the claim followed). Skipped when any call already
            # claimed individually.
            if (_probe is not None and not _batch_claimed
                    and _STATUS.search(text or "") and _batch_last is not None):
                _ord, _nm, _tg, _ex = _batch_last
                _probe.claimed(_ord, f"{_nm} {_tg}", _ex,
                               file_changed=batch_changed)
            # Not after a page move either (2026-11-29): the page the step asked about
            # is only in the result, so the model reads it first - one more call.
            if batch_page_moved and (batch_done or _STATUS.search(text or "")):
                logger.info("[run_node] conv=%s no same-answer close: the page moved",
                            ctx.conv_id)
            if (not batch_failed and not batch_changed and not batch_page_moved and not batch_needs_read
                    and (batch_done or _STATUS.search(text or ""))):
                ok, _reason, summary = _status(text or "")
                if batch_done:
                    ok = True
                    summary = "\n".join(batch_summaries) or summary
                if ok and missing:
                    _resolve_claims("premature")
                    if nudged:
                        return NodeResult(False, missing, calls, missing, helped=helped)
                    nudged = True
                    _add(HARNESS_NOTE, {"role": "user", "content": missing})
                    continue
                if ok:
                    logger.info("[run_node] conv=%s done in the tool answer: %d call(s), "
                                "last_cmd_failed=%s", ctx.conv_id, len(calls),
                                bool(last_command_failed))
                    # AC14.2: the closing rule ACCEPTED this batch's claim -
                    # correct. (A rejected claim below is premature: the rule
                    # judged it and the loop continued.)
                    _resolve_claims("correct")
                    # Each call keeps its own head: the answer sits near the
                    # top of a result (186 stored searches: the fact at char
                    # <= 2,144), and one head+tail window over three joined
                    # 9k results dropped the middle one whole (eval r09
                    # conv-810: three searches, the reply said two were missing).
                    if not batch_has_data and last_data is not None:
                        # The data came in an EARLIER batch and the closing one only looked elsewhere: keep the
                        # data (2026-12-02, conv-11844: Gmail returned 5 emails, a stray mcp_search closed the step,
                        # the synthesis saw no email and replied "only one unread message").
                        batch_results.insert(0, last_data[0])
                        batch_refs.insert(0, last_data[1])
                    _share = max(ctx.result_chars // max(1, len(batch_results)),
                                 NODE_BLOCK_HEAD)
                    _blocks = [_b if len(_b) <= _share
                               else _b[:_share] + (
                                   "\n[...rest of this result cut; full text: "
                                   + _ref_line(*_r) + "]"
                                   if _r[0] else "\n[...rest of this result cut...]")
                               for _b, _r in zip(batch_results, batch_refs)]
                    if _manifest_only:
                        return NodeResult(True, summary.strip(), calls,
                                          last_command_failed=bool(last_command_failed),
                                          helped=helped, check_passed=True)
                    return NodeResult(True, (summary + "\n\nTool results:\n"
                                             + "\n\n".join(_blocks)).strip(),
                                      calls, last_command_failed=bool(last_command_failed),
                                      helped=helped)
                _resolve_claims("premature")
            if ctx.repair and not missing and not batch_failed:
                _resolve_claims("correct")
                return NodeResult(True, ctx.repair.hint, calls, helped=helped)
            if ctx.repair and ctx.repair.unmeasurable and ctx.repair.stalled:
                # The checker cannot measure this request: more calls and a closing
                # summary cannot change the verdict (live iris-460: 72 s after the stall).
                _resolve_claims("untested")
                return NodeResult(False, ctx.repair.hint, calls, error=ctx.repair.hint, helped=helped)
            if ctx.repair and ctx.stall_calls and ctx.repair.idle >= ctx.stall_calls:
                ctx.repair.stalled = True
                progress["stop"] = "stall"
                break
            if ctx.wb_node and failed_window >= 6:
                repair_stalled = True
                progress["stop"] = "stall"
                break
            # Calls of one answer are ONE look (iris-546: nine materials read in two answers ended the
            # step before it made anything).
            progress["last"] = min(len(calls), progress["last"] + max(0, len(tool_calls) - 1))
            if ctx.stall_calls and len(calls) - progress["last"] >= ctx.stall_calls:
                progress["stop"] = "stall"     # no producing call in the window: not progress
                break
            if len(calls) >= call_cap:
                # E2: an escalation is never the last call - its repaired attempt gets ONE more.
                if _escalated_now and not extra_call_used:
                    extra_call_used = True
                    call_cap += 1
                else:
                    break
        # Calls or time spent with work still requested: the node closes and
        # says honestly whether its step is met - only an explicit
        # `STATUS: done` counts; the DER verifies and decides what is next.
        if (ctx.wb_node and ctx.check and progress["stop"] == "stall"
                and not check_failures and ctx.stats.get("exploring")):
            # The required outputs never materialized. A summary cannot turn
            # an unchecked exploration into a passed Workbench result.
            _resolve_claims("untested")
            return NodeResult(False, "", calls, error="workbench_exploration_stalled")
        if ctx.repair:
            # The repair checker owns the verdict and the reply (run.py returns its hint;
            # finalize gates on current()). A closing self-summary changes neither and
            # cost 35-74 s per unverified repair (live iris-460, iris-462).
            _resolve_claims("untested")
            ok = ctx.repair.current()
            logger.info("[run_node] conv=%s repair closed without summary: %d call(s), verified=%s",
                        ctx.conv_id, len(calls), ok)
            return NodeResult(ok, ctx.repair.hint, calls, error="" if ok else ctx.repair.hint, helped=helped)
        why = ((f"{failed_window} failed checks without a new required output" if repair_stalled else
                f"no progress in the last {ctx.stall_calls} calls" if progress["stop"] == "stall" else
                "the step's context is full - handing on to a fresh continuation"
                if progress["stop"] == "fold" else
                f"step call limit reached ({len(calls)} calls)" if len(calls) >= call_cap
                else "node time budget used up"))
        _add(HARNESS_NOTE, {"role": "user", "content": (
            f"Stop here: {why}. Say in a few lines what you did and what you found. End "
            "with `STATUS: done` if this step's goal is met, or `STATUS: failed: <what is "
            "missing>`.")})
        # CLM TG-2 replay finding: the closing call skipped the shrink, so on a
        # small window the router cut it blind. Off when ctx.window is 0.
        # The closing call keeps the node's tool block with tool_choice="none": a chat
        # template that declares tools FIRST (Inkling) re-read the whole history when the
        # block vanished - live iris-507, 10,237 tokens in 81 s for a 193-token summary.
        if (ctx.board_focus or deferred) and not ctx.wb_node:
            tools = _board_view(tools)
        _shrink(tools)
        _msgs = _with_task(_render_messages())
        _band(_note_peak(ctx, _msgs, tools))
        try:
            text, _think, _ = ctx.generate(role, _msgs, tools=tools or None, tool_choice="none",
                                           max_tokens=1024, temperature=0.2, timeout_s=120.0)
        except TypeError:   # a generate that takes no tool_choice: the plain closing call
            text = ""
        if not (text or "").strip():
            # A provider that ignores "none" answered with a call: write the summary plainly.
            logger.info("[run_node] conv=%s closing call gave no text with tools - asking without",
                        ctx.conv_id)
            text, _think, _ = ctx.generate(role, _msgs, tools=None, max_tokens=1024,
                                           temperature=0.2, timeout_s=120.0)
        # AC14.2: a call-limit or time-budget break never adjudicated a claim
        # (the forced STATUS is the same model grading itself with no fresh
        # evidence) - UNTESTED, excluded from the fit and counted.
        _resolve_claims("untested")
        ok, reason, summary = _status(text or "")
        ok = ok and bool(_STATUS.search(text or ""))
        if repair_stalled:
            ok, reason = False, why
        if missing:
            ok, reason = False, missing
        logger.info("[run_node] conv=%s closed (%s): %d call(s), success=%s",
                    ctx.conv_id, why, len(calls), ok)
        body = summary if ok else (text or "")
        if last_data is not None:
            # The data the step DID gather stays with it (2026-12-02): closed by the limit, a step returned only its
            # summary and 300-char excerpts, so the reply and the split child that continues it gathered it again.
            blk = last_data[0]
            share = max(ctx.result_chars, NODE_BLOCK_HEAD)
            body = (body.strip() + "\n\nTool results:\n"
                    + (blk if len(blk) <= share else blk[:share] + "\n[...rest of this result cut...]")).strip()
        return NodeResult(ok, body, calls,
                          "" if ok else (reason or why),
                          last_command_failed=bool(last_command_failed), helped=helped,
                          # a stall is not a productive stop: no continuation of a node that
                          # stopped making things (it would loop); a fold or a backstop is
                          bound_stop=(not ok) and progress["stop"] != "stall")
    except Exception as exc:  # noqa: BLE001 — a broken node is a failed step, not a crashed turn
        # AC14.2: an exception never adjudicated a claim - UNTESTED.
        _resolve_claims("untested")
        logger.warning("[run_node] conv=%s failed: %s", ctx.conv_id, exc)
        return NodeResult(False, text or "", calls, f"{type(exc).__name__}: {exc}", helped=helped)
