#!/usr/bin/env python3
"""
Tool Registry — single source of truth for agent tool capabilities.

Pillar A of the Agent + DER Unification Plan
(see docs/plans/2026-07-12-agent-der-unification.md).

Every tool the agent can call is described ONCE here as declarative
``ToolSpec`` metadata: pure data plus *string* executor references
(``executor`` / ``mcp_server`` / ``mcp_tool``).  That means this module can be
imported at startup WITHOUT pulling in any heavy internals (ML models, MCP
servers, GUI operators, the agent kernel).  Actual execution is resolved
lazily at call time by the dispatcher (tool_bridge.py), which is migrated to
read from this registry in Phase 2.

Design notes / deviations from the plan's illustrative dataclass:
  * ``permission_tier`` uses the LIVE ``PermissionTier`` values
    ("read_only" / "side_effect" / "destructive") from permissions.py, not the
    plan's illustrative "low" / "medium" / "high".  This lets Phase 2's
    ``classify_tool`` read the tier directly without a mapping layer.
  * ``capability_allowed`` reads capability flags through injectable provider
    functions (``set_capability_providers``) instead of importing
    ``agent_kernel`` directly.  This (a) avoids an import cycle, (b) keeps this
    module importable with zero heavy side-effects, and (c) makes the gate
    trivially unit-testable.  The kernel wires the real providers at startup
    (Phase 2).
  * Two extra fields support later phases:
      - ``critical``      — Caducean COMPRESS queue modulation (Phase 5) keeps
                            only critical=True steps when rec == 1 (COMPRESS).
      - ``parallel_safe`` — Phase 4 concurrent execution runs parallel_safe
                            tools via asyncio.gather.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

logger = __name__ if isinstance(__name__, str) else "tool_registry"
import logging
logger = logging.getLogger(__name__)


@dataclass
class ToolSpec:
    """Declarative description of a single agent tool."""

    name: str
    description: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    # Names of parameters the tool cannot run without. validate_tool_call
    # enforces this ONLY for specs that list a name here, so a spec that declares
    # no requirements behaves exactly as it did before. The parameter dicts
    # already mark optionality with "optional": True; this field is the
    # enforcement switch, not a second schema (item-4, 2026-09-24).
    required: List[str] = field(default_factory=list)
    category: str = "system"
    aliases: List[str] = field(default_factory=list)
    requires_internet: bool = False
    requires_desktop: bool = False
    # Live PermissionTier values from permissions.py: read_only | side_effect | destructive
    permission_tier: str = "read_only"
    # Where/how the tool executes.  Pure string refs — no heavy imports.
    executor: str = "internal"          # internal | mcp | dev | crawler | research | memory
    mcp_server: Optional[str] = None
    mcp_tool: Optional[str] = None
    # Caducean COMPRESS keeps only critical steps (Phase 5)
    critical: bool = False
    # Phase 4 concurrent execution: safe to run via asyncio.gather
    parallel_safe: bool = False
    # Long-running tools (e.g. crawler_query) may block for up to a minute. When
    # True, execute_tool wraps the run with a periodic narration heartbeat so the
    # user hears progress instead of silence. This is a tool CAPABILITY, not a
    # mode check — the DER operator reads it uniformly (blueprint: no mode-driven
    # fan-out; all behavior collapses into the one operator). See pin_9e97e21340e7.
    long_running: bool = False
    # Session-326: internal recovery nodes (e.g. search_discovery) keep a
    # ToolSpec so NodeSpec registration stays loud, but the LLM must never
    # see them — the bridge cannot execute them. get_registry_tools skips
    # hidden specs; the node router still consults them.
    hidden: bool = False
    # The tool enforces its own consent (browser_* run every action through the
    # click-safety gate), so the generic permission prompt never fires for it.
    self_gated: bool = False
    # CHAT-only mode gate: the chat menu offers this tool only in developer
    # mode. The DER registry still lists it in personal mode (that behaviour
    # predates this flag and is unchanged). Pinned by
    # tests/unit/test_chat_tools_include_ripgrep.py and
    # tests/contract/test_tool_menu_parity_contract.py.
    developer_only: bool = False


# ── Registry storage ────────────────────────────────────────────────────────
_REGISTRY: Dict[str, ToolSpec] = {}
_ALIAS_INDEX: Dict[str, str] = {}

# Capability flag providers — injected at runtime to avoid an import cycle with
# agent_kernel.  Defaults are FAIL-CLOSED: if a provider is not wired, the
# capability is DENIED.  The web-mode gate is an open/close switch controlled by
# the frontend toggle (set_web_mode -> set_global_internet_access). When unwired
# or off, the agent must have ZERO internet tools — never fail open
# (see pin_9e97e21340e7).
_internet_provider: Callable[[], bool] = lambda: False
_desktop_provider: Callable[[], bool] = lambda: False


def set_capability_providers(
    internet: Optional[Callable[[], bool]] = None,
    desktop: Optional[Callable[[], bool]] = None,
) -> None:
    """Wire the real capability-flag getters (called once at kernel startup)."""
    global _internet_provider, _desktop_provider
    if internet is not None:
        _internet_provider = internet
    if desktop is not None:
        _desktop_provider = desktop


def register_tool(spec: ToolSpec) -> ToolSpec:
    """Register a tool spec.  Idempotent; rebuilds the alias index."""
    _REGISTRY[spec.name] = spec
    for alias in spec.aliases:
        _ALIAS_INDEX[alias] = spec.name
    return spec


# ── Node metadata (REQ-2, docs/specs/dag-node-execution-model) ─────────────────
# The registry carries OPTIONAL node metadata. A tool that never declares a
# NodeSpec behaves exactly as it does today (REQ-7 AC1 — strangler-fig); a
# declared node gains routable outcomes, artifact types, and advertised
# recovery (REQ-2 AC2). REQ-2 AC1: this extends the EXISTING registry — no
# third registry.
_NODE_SPECS: Dict[str, "NodeSpec"] = {}


def register_node(spec: "NodeSpec") -> "NodeSpec":
    """Register node metadata for an already-registered tool.

    REQ-2 edge / CT-8: two nodes registering the same name is forbidden —
    registration FAILS LOUDLY at startup rather than silently shadowing.
    (Deliberately NOT idempotent, unlike ``register_tool``: a duplicate node
    declaration is a programming error, not a rebuild artifact.)

    The underlying ToolSpec must already exist in the registry (its fields are
    the node's execution contract); registering node metadata for an unknown
    tool is also a loud failure, never a silent orphan.
    """
    from backend.agent.nodes.spec import NodeSpec  # lazy — no import cycle

    if not isinstance(spec, NodeSpec):
        raise TypeError(
            f"register_node requires a NodeSpec, got {type(spec).__name__}"
        )
    if spec.name not in _REGISTRY:
        raise ValueError(
            f"register_node({spec.name!r}): no ToolSpec registered for this name; "
            f"register the tool first"
        )
    if spec.name in _NODE_SPECS:
        raise ValueError(
            f"register_node({spec.name!r}): duplicate node registration — a node "
            f"name may be registered exactly once (REQ-2 edge, CT-8)"
        )
    _NODE_SPECS[spec.name] = spec
    # Wire the node into the router's advertisement table (REQ-4 AC1).
    try:
        from backend.agent.nodes.router import get_node_router

        get_node_router().register_node(spec)
    except Exception:  # pragma: no cover - router wiring is best-effort
        logger.warning("register_node(%s): router wiring deferred", spec.name)
    return spec


def get_node_spec(name: str) -> Optional["NodeSpec"]:
    """Node metadata for *name*, or None when the tool is undeclared (REQ-2 AC5)."""
    return _NODE_SPECS.get(name)


def get_all_node_specs() -> List["NodeSpec"]:
    """Every declared node spec (REQ-2 AC2/AC3 introspection)."""
    return list(_NODE_SPECS.values())


def declare_default_node_metadata() -> int:
    """Declare NodeSpecs for tools that are first-class nodes by registration
    alone (REQ-6 AC4 — no backend code change; the modules stay untouched).

    This is the REQ-6 proof: the five ``vision.*`` MCP tools, the media
    (audio/STT) tools, and the web tools become nodes purely by declaring
    their artifact types and advertised recovery here. Registration is
    idempotent (a tool already declared is skipped). Returns the number of
    declarations applied.
    """
    from backend.agent.nodes.outcome import Reason  # lazy — no import cycle
    from backend.agent.nodes.spec import NodeSpec

    _declared = 0
    # Artifact kind per tool: what the node produces (REQ-6 AC2).
    # NOTE: crawler_query's NodeSpec is owned by the capabilities facade
    # (_register_crawler_query_composite — it carries composite_of metadata);
    # declaring it here too would trip register_node's duplicate guard (CT-8).
    _produce: Dict[str, str] = {
        # vision.* MCP tools -> "frames" / "text" artifacts
        "vision_detect_element": "text",
        "vision_analyze_screen": "text",
        "vision_validate_action": "text",
        "vision_get_context": "text",
        # media / STT pipeline -> large artifacts by REFERENCE (D7)
        "transcribe_media": "audio_ref",
        "analyze_video_frames": "video_ref",
        "clip_video": "video_ref",
        # web tools
        "search": "pages",
        # memory / research
        "recall_memory": "text",
        "improve_self": "text",
    }
    # Nodes whose backing service can be absent -> UNAVAILABLE + route around
    # (REQ-6 AC5): vision tools emit UPSTREAM_ERROR when the vision server is
    # down; media tools likewise.
    _emits: Dict[str, frozenset] = {
        "vision_detect_element": frozenset({Reason.UPSTREAM_ERROR}),
        "vision_analyze_screen": frozenset({Reason.UPSTREAM_ERROR}),
        "vision_validate_action": frozenset({Reason.UPSTREAM_ERROR}),
        "vision_get_context": frozenset({Reason.UPSTREAM_ERROR}),
        "transcribe_media": frozenset({Reason.UPSTREAM_ERROR, Reason.NO_CANDIDATES}),
        "analyze_video_frames": frozenset({Reason.UPSTREAM_ERROR, Reason.NO_CANDIDATES}),
        "clip_video": frozenset({Reason.UPSTREAM_ERROR}),
        "search": frozenset({Reason.NO_CANDIDATES, Reason.TRANSPORT_ERROR}),
    }
    for _name, _prod in _produce.items():
        if _name in _NODE_SPECS:
            continue
        _spec = _REGISTRY.get(_name)
        if _spec is None:
            continue  # tool not registered — nothing to declare
        try:
            register_node(NodeSpec(
                tool=_spec,
                produces=_prod,
                emits_reasons=_emits.get(_name, frozenset()),
                recovers_reasons=frozenset(),
            ))
            _declared += 1
        except Exception:  # pragma: no cover - best-effort declaration
            logger.warning("declare_default_node_metadata(%s) failed", _name)
    return _declared


# ── The Oracle's decision line per tool (2026-10-11) ────────────────────────
# What the decision model reads beside each tool's option code ("A Read a
# file's current text ..."). The tool `description` is written for the LLM
# that fills the ARGUMENTS (long, about parameters); the decision model was
# trained on short "when to choose" lines (the Decision Index criteria shape:
# "billing: Charges, refunds, invoices"). Each line names WHEN the tool is the
# right next action, including its precondition - the measured main error
# (edit_file chosen where the model first reads the file, because an edit needs
# the exact current text) is a precondition the old option text never stated.
# A tool on the node menu without a line here fails
# test_oracle_tool_hints_contract: a new tool must declare how it is chosen.
ORACLE_HINTS: Dict[str, str] = {
    # read / edit / write speak the words of the step facts line (node_executor.
    # step_facts: "exists", "read in this step", "does not exist yet"), so the
    # option the facts point to says so in the same words.
    "read_file": "Read a file that exists but is not read in this step (named, or seen in the last result)",
    "edit_file": "Change part of a file that was already read in this step",
    "write_file": "Create a file that does not exist yet, or replace a whole file with new content",
    "grep_files": "Search inside files for a word, name or pattern when the file is not known",
    "glob_files": "Find files by name pattern (for example *.py or test_*.py)",
    "list_directory": "List what is in a folder - when the files present are not known yet",
    "create_directory": "Create a new folder",
    "run_command": "Run a shell command: run the tests, run a program, or check something",
    "git_status": "Show which files changed in the git repository",
    "git_diff": "Show the exact changes made to files in the git repository",
    "read_command_output": "Read more output from a command that is still running",
    "stop_command": "Stop a command that is still running",
    # Search READS the web to answer; the live browser ACTS on a site (click,
    # type, log in, use its own search). The two lines say which is which so
    # one request does not bounce between the paths.
    "browser_open": "Open a web address in the live browser to act on a site (click, type, log in) - the first browser step",
    "browser_observe": "List the clickable and typeable elements of the page open in the live browser",
    "browser_act": "Click, type into or select an element on the page open in the live browser",
    "browser_explore": "Read several pages linked from the open page that match the goal",
    "search": "Search the web for pages about a question - to read and answer, not to act on a site",
    "crawler_query": "Fetch and read the text of web pages for a question or a known address",
    "open_url": "Show a web address to the user in the browser panel, without clicking or typing on it",
    "screenshot_page": "Show the user a picture of a web page - the page open in the live browser, or an address",
    "launch_app": "Start a desktop application for the user",
    "open_file": "Open a file in the user's default desktop application",
    "get_system_info": "Report facts about this computer (system, CPU, memory, disks)",
    "recall_memory": "Look up what was said or learned in earlier conversations",
    "create_artifact": "Hand the user a finished report, file or page with a title",
    # workspace hub board tools (T4.4/T4.6, REQ-15): the project whiteboard
    "board_read": "See the project board: its plates, tasks, open comments and what the user is looking at",
    "board_find": "Find plates on the board by words, kind or status - for a big board or a named plate",
    "board_open": "Read the full content of one board plate - after board_read or board_find named it",
    "board_add": "Put a new plate (note, document, code, page, image, video, task, frame) on the board",
    "board_update": "Write a new version of a board plate the user or IRIS made - after board_open",
    "board_remove": "Take plates off the board (the user can restore them)",
    "board_layout": "Move, resize, fold, park, frame, link or arrange plates on the board",
    "board_task": "Add a task to the board or move or close a task bead",
    "board_comments": "Read the user's comment threads on the board",
    "board_reply": "Answer a user's comment thread on the board",
    "board_comment": "Leave a note or question for the user on a board plate",
    "board_snapshot": "Save or restore a board snapshot, or undo the last board change",
    "board_view": "Take a picture of the board as the user sees it, to look at it",
    "board_film": "Film the real board as a video clip while it flies, zooms and steps into plates",
    "board_record": "Record the live board while you work on it (start, do the work, stop)",
    "video_card": "Make a title, feature or end card clip in the IRIS look",
    "video_graphic": "Film a JavaScript code plate by object_id or an HTML animation frame by frame",
    "video_text": "Make animated text to overlay: headline, kinetic, typewriter, counter, lower third",
    "video_sound": "Make a sound effect for a video: whoosh, riser, impact, tick, chime, swipe",
    "video_import": "Bring the user's own image, video or audio file into a video",
    "image_edit": "Create editable layers from JavaScript/Three.js (from_code, rebuild), HTML or a design",
    "image_export": "Render a full design, drawing or named layer to PNG, JPG or WebP and inspect it",
    "page_edit": "Change a web page plate by CSS selector: text, styles, attributes, insert or remove parts",
    "craft_guide": "Read the craft notebook for a medium: what makes it work, styles (lenses) and how to judge it",
    "video_review": "Have a demanding critic review a video plate: what is generic, empty or flat, and how to push it",
    "scene_edit": "Build a 3D scene on the board: shapes, text and image panels, materials, lights, camera, animation, rigs",
    "scene_render": "Film a 3D scene plate into a clip or one still, for a video shot or layer",
    "cad_generate": "Build a measured CAD part from a Forge operation tree in mm",
    "cad_edit": "Edit a CAD part by a JSON patch and recheck the solid",
    "cad_inspect": "Open a CAD part with its program, faces, dimensions and checks",
    "cad_export": "Export a CAD part to STL, GLB, OBJ, SVG section or 3MF",
    "scene_export": "Export a 3D scene plate as a GLB, glTF, OBJ, STL, PLY or USDZ file",
    "board_blueprint": "Plan the whole piece as a detailed blueprint before making it: tools, taste, design system, parts",
    "board_library": "The studio library: tagged motion graphics, transitions, effects, looks, text, 3D, sound, layouts",
    "helper_strands": "Give independent pieces of the work to helper strands that run together, and get their reports",
    "plan_expand": "Add goals the plan is missing, found while working - the plan grows, not only on failure",
    "tool_help": "Read one tool's full description and parameters before calling it",
    "board_verdict": "Record the user's verdict (good, mixed, bad) on an output they judged",
    "page_check": "See a web page plate at phone, tablet and desktop sizes; find errors and accessibility issues",
    "video_beats": "Find a music track's tempo, beats, bars and drops to cut a video on the music",
    "video_voice": "Make a voice-over line in IRIS's voice for a video",
    "video_music": "Make a music bed for a video: ambient, pulse, cinematic or bright",
    "video_edit": "Create a video plate or edit it: shots, camera moves, color, transitions, overlays, sound",
    "video_export": "Render a video plate to an MP4 file for the user and check it",
    "video_inspect": "Check a clip or an export: length, sound, loudness, black picture, frames",
    # custom MCP servers (backend/mcp/custom_servers, 2026-12-01)
    "mcp_list_servers": "List the connected services (Gmail, Discord, custom MCP servers) and the tools each offers",
    "mcp_call": "Use a tool of a connected service (Gmail, Discord, a custom MCP server) - after mcp_list_servers",
    "mcp_add_server": "Set up an MCP server found with mcp_search or built (the user approves first)",
    "mcp_search": "Find an existing MCP server for an app or service (Blender, a game, a website) - before adding one",
    "mcp_scaffold_server": "Build a new MCP server from the template - only when mcp_search found none that fits",
    # The menu's two control labels (tool_decision._DE_DELEGATE / _DE_NONE).
    # MEASURED 2026-11-03 (replay of 250 recorded d1-2B states): the old
    # line ("Not sure - let the model choose the tool") made DELEGATE the
    # model's answer whenever it hesitated - 56 of the disagreements were
    # DELEGATE picks where the Brain had used a real tool (edit_file 21,
    # run_command 19, read_file 16). The line now says WHEN to delegate.
    # The two control labels carry NO hint (measured 2026-11-03): any text
    # that describes DELEGATE as a fallback ("not sure - let the model
    # choose") pulls the model to it. Replay of 250 recorded d1-2B states:
    # with the invitation 56 of the disagreements were DELEGATE picks and
    # the agreement was 0.632; with a narrower invitation it was 75 picks
    # and 0.540; with NO text (the bare name, as the descriptions variant
    # does) there were ZERO DELEGATE disagreements, the agreement was 0.700
    # and the out-of-fold AUROC was 0.7104.
    #
    # NONE is bare too: with its line the agreement fell to 0.672 and the
    # out-of-fold AUROC to 0.7212 (measured on the same 250 states).
}


def oracle_hint(name: str, description: str = "") -> str:
    """The decision line for ``name``; the first sentence of ``description``
    (bounded) when the tool declares none - never empty for a named tool."""
    hint = ORACLE_HINTS.get(name)
    if hint:
        return hint
    first = (description or "").split(". ")[0].strip()
    return first[:120] or name.replace("_", " ")


def resolve_tool(name: str) -> Optional[ToolSpec]:
    """Normalize a tool name (alias-aware) to its canonical ToolSpec.

    Returns None if the name is unknown (and not a known alias).
    """
    if name in _REGISTRY:
        return _REGISTRY[name]
    if name in _ALIAS_INDEX:
        return _REGISTRY[_ALIAS_INDEX[name]]
    return None


def validate_tool_call(
    tool_name: str, params: Optional[Dict[str, Any]]
) -> "tuple[bool, str]":
    """Pre-execution validation for a planned step (RC1).

    Returns (is_valid, error_message). The dominant permanent-error class is an
    UNKNOWN tool name (the historical ``tool:null`` bug) — a step that names a
    tool the registry has never heard of can never succeed, so it is routed to
    graft recovery before execution instead of failing at runtime.

    NOTE (amended 2026-09-24, item-4): parameter requiredness IS enforced, but
    only where a spec declares it in ``ToolSpec.required``. Live evidence: the
    escalation twice named ``ask_user_question`` with NO arguments, the call
    passed this check, was dispatched, and the handler refused it
    (``invalid_params: 'Question text is required'``) — a paid round trip and a
    graft chain for a call that could never run. A spec that lists no required
    name keeps the old behaviour exactly, so nothing is newly rejected without
    its own declaration.
    """
    spec = resolve_tool(tool_name)
    if spec is None:
        return False, f"Tool '{tool_name}' not found in registry"
    if params is not None and not isinstance(params, dict):
        return False, f"Tool '{tool_name}' params must be a dict, got {type(params).__name__}"
    _required = [p for p in (getattr(spec, "required", None) or []) if p]
    if _required:
        _p = params or {}
        _missing = [
            name for name in _required
            if _p.get(name) in (None, "") or name not in _p
        ]
        if _missing:
            return False, (
                f"Tool '{tool_name}' is missing required parameter(s): "
                + ", ".join(_missing)
            )
    return True, ""


def capability_allowed(spec: ToolSpec) -> bool:
    """Declarative gate consolidation (Pillar A).

    Replaces the scattered InternetGate / DesktopGate checks in tool_bridge
    with one capability check.  Reads flags through injected providers so this
    module never imports agent_kernel.
    """
    if spec.requires_internet and not _internet_provider():
        return False
    if spec.requires_desktop and not _desktop_provider():
        return False
    return True


def capability_denied_by(spec: ToolSpec) -> Optional[str]:
    """Name the capability that actually denies a spec, or None if allowed.

    Unlike ``capability_allowed`` (a boolean), this tells the caller WHICH
    gate closed — "internet" or "desktop" — so the error message matches the
    real cause. REQ-16/T29: ``open_url`` now sets BOTH flags, so a
    flag-presence check alone cannot tell internet-denied from
    desktop-denied; the dispatcher uses this to report the true blocker.
    """
    if spec.requires_internet and not _internet_provider():
        return "internet"
    if spec.requires_desktop and not _desktop_provider():
        return "desktop"
    return None


def is_parallel_safe(tool_name: Optional[str]) -> bool:
    """Phase 4b: authoritative source of truth for concurrent execution.

    A step is safe to run concurrently with other ready steps IFF its tool is
    routed to an MCP server OR its registry spec is marked ``parallel_safe``.
    This is the single gate the DER loop uses to decide whether a step may
    enter the concurrent batch — it does NOT rely on the LLM planner emitting
    the flag (which was unreliable).

    Routing-based rule (general policy): any tool executed by a registered /
    connected MCP server (vision, browser, file_manager, system, app_launcher,
    gui_automation, github, internal, and any future server such as Blender)
    is ``parallel_safe`` — each MCP server is an independent process/connection
    that handles concurrent calls.  Ordering of steps that genuinely depend on
    each other is enforced by the DER dependency graph (``depends_on``), not by
    serializing here.  Non-MCP tools fall back to their explicit
    ``parallel_safe`` flag (mutating/stateful tools such as run_command,
    git_commit, gui click, crawler_query are False).

    Returns False for unknown / None tools (fail-closed — never parallelize an
    unrecognized tool).
    """
    if not tool_name:
        return False
    spec = resolve_tool(tool_name)
    if spec is None:
        return False
    # MCP-executed tools run in independent server processes -> safe to parallelize
    # by default.  Exception: destructive SYSTEM-control tools (shutdown/restart/
    # lock) act on the whole machine, so they must stay serial even though MCP.
    if spec.executor == "mcp" or getattr(spec, "mcp_server", None):
        if getattr(spec, "mcp_server", None) == "system" and spec.permission_tier == "destructive":
            return False
        return True
    return bool(spec.parallel_safe)


def get_all_specs() -> List[ToolSpec]:
    """All registered specs (no gating).  Primarily for tests / introspection."""
    return list(_REGISTRY.values())


# JSON Schema keywords carried from an internal parameter spec to the provider.
_SCHEMA_KEYWORDS = ("enum", "items", "minimum", "maximum")


def to_function_schema(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Convert IRIS-internal tool descriptors to provider function-calling schema.

    IRIS's internal shape puts the parameters in a BARE PROPERTY MAP::

        {"name": "vision_detect_element",
         "parameters": {"description": {"type": "string", ...}}}

    A provider expects JSON Schema, where ``parameters`` is an object and
    ``description`` is one of its RESERVED STRING fields::

        {"parameters": {"type": "object",
                        "properties": {"description": {...}},
                        "required": [...]}}

    Passing the internal shape through unconverted puts an object where the
    schema reserves a string. OpenAI-compatible endpoints tolerate it; Cohere
    validates strictly and rejects the whole request::

        API returned 422: invalid type: parameter
        'tools.function.parameters.description' is of type object but should be
        of type string

    Observed live 2026-08-16 with Tool bound to Cohere: every tool call failed
    while the identical payload worked on Cerebras. This is exactly the failure
    mode a model-agnostic product cannot have — a tool schema that is valid only
    for the provider it happened to be developed against.

    Any property named ``description``, ``type``, ``required`` or ``properties``
    triggers it; ``vision_detect_element`` has one, so the break is not exotic.

    This function is the ONE converter. ``AgentKernel._get_openai_tools`` and
    ``ToolDecisionBox`` both route through it — they used to have separate
    handling, and only one of them converted at all.
    """
    out: List[Dict[str, Any]] = []
    for t in tools or []:
        props: Dict[str, Any] = {}
        required: List[str] = []
        for pname, pspec in (t.get("parameters") or {}).items():
            if not isinstance(pspec, dict):
                # A bare {"name": "string"} style entry — treat it as the type.
                props[pname] = {"type": str(pspec) or "string", "description": ""}
                required.append(pname)
                continue
            props[pname] = {
                "type": pspec.get("type", "string"),
                "description": pspec.get("description", "") or "",
            }
            # Keep the constraints the model needs to form a valid call
            # (execution audit B15, 2026-09-29): enums were dropped, and an
            # array with no `items` is rejected by strict providers.
            for _kw in _SCHEMA_KEYWORDS:
                if _kw in pspec:
                    props[pname][_kw] = pspec[_kw]
            if props[pname]["type"] == "array" and "items" not in props[pname]:
                props[pname]["items"] = {"type": "string"}
            if not pspec.get("optional", False):
                required.append(pname)
        out.append(
            {
                "type": "function",
                "function": {
                    "name": t.get("name", ""),
                    "description": t.get("description", "") or "",
                    "parameters": {
                        "type": "object",
                        "properties": props,
                        "required": required,
                    },
                },
            }
        )
    return out


_SAVE_AS_TOOLS = frozenset({"board_view", "board_film", "board_record", "video_graphic", "video_text", "video_card",
                            "video_voice", "video_music", "video_sound"})


def _plan_tool_specs() -> List[ToolSpec]:
    """Tools every DER step has (2026-12-07): grow the plan from what the step learned
    (graph expansion, der/run.py der_expand_graph), and read a tool's schema before a call
    (promo gate A13: the agent probed parameters by error)."""
    ro = dict(category="planning", executor="internal", requires_internet=False, permission_tier="read_only")
    return [
        ToolSpec(name="plan_expand", description=(
            "Grow the plan from what this step discovered - not only when something fails. Propose goals the "
            "plan is missing (e.g. 'the board is empty: stage real content before filming', 'design a "
            "background on the image plate', 'review and push the cut'). Each goal runs after this step by "
            "default (after=[step ids] to change that); before=[step ids] makes planned steps that have not "
            "started wait for it. The goals join the plan when this step settles; then finish this step."),
            parameters={"goals": {"type": "array", "description": (
                "Up to 4 goals: [{goal: what to do (one outcome), part: pending dependent part ID to refine (optional), after: [step ids] (optional), "
                "before: [step ids] (optional), why: what you found that needs it}]"),
                "items": {"type": "object"}}},
            required=["goals"], **ro),
        ToolSpec(name="helper_strands", description=(
            "Open helper strands in this thread, one per independent piece, run them together and wait for "
            "their reports. Each helper is an agent with its own context: it sees only its task. Give plate "
            "addresses, files and limits in the task. Never give two helpers the same plate or file."),
            parameters={"helpers": {"type": "array", "description": (
                "Up to 4: [{name: short name of the strand, task: the complete instruction and what to report}]"),
                "items": {"type": "object"}}},
            required=["helpers"], **ro),
        ToolSpec(name="tool_help", description=(
            "Read one tool's full description, its parameters (type, meaning, required or optional) - "
            "before calling a tool whose parameters you are not sure of."),
            parameters={"name": {"type": "string", "description": "The tool name, e.g. video_edit"}},
            required=["name"], parallel_safe=True, **ro),
    ]


def _board_tool_specs() -> List[ToolSpec]:
    """The workspace hub board tools (backend/workspace/board_tools.py, REQ-15).

    Every write is by IRIS, grouped by turn, and undoable by the user; a plate's
    address is `obj:<id>` (board_read returns it). Small schemas: one object per
    call, the content argument is the only large field (REQ-15 AC7)."""
    o = {"optional": True}
    addr = {"type": "string", "description": "A plate address from board_read/board_find, e.g. obj:abc123"}
    kinds = ["note", "document", "code", "data", "diagram", "page", "image", "video", "audio",
             "animation", "model3d", "cad", "pdf", "file", "task", "frame", "terminal"]
    ro = dict(category="board", executor="internal", requires_internet=False, permission_tier="read_only")
    side = dict(ro, permission_tier="side_effect")
    preview_args = {"port": {"type": "integer", "description": "A listening project port", **o},
                    "html_path": {"type": "string", "description": "Instead, one project HTML file", **o}}
    from backend.workspace.forge.schema import PROGRAM
    specs = [
        ToolSpec(name="cad_generate", description="Build a checked Forge CAD plate in millimetres. "
                 "Example: forge=1, parts={base:{op:box,size:[40,40,40]}}. Set center=true on both "
                 "operands of a difference to drill through the centre.",
                 parameters={"program": PROGRAM, "title": {"type": "string", **o}},
                 required=["program"], **ro),
        ToolSpec(name="cad_edit", description="Apply JSON Patch operations add, remove or replace to the "
                 "inspected program. A failed feature leaves the old version current.",
                 parameters={"object_id": addr, "base_version": {"type":"integer"},
                             "patch": {"type":"array", "items":{"type":"object"}}},
                 required=["object_id", "base_version", "patch"], **ro),
        ToolSpec(name="cad_inspect", description="Read a CAD program, checks, face names and measures.",
                 parameters={"object_id": addr}, required=["object_id"], **ro),
        ToolSpec(name="cad_export", description="Export a named CAD part. SVG is a mid-plane section.",
                 parameters={"object_id": addr, "format":{"type":"string","enum":["stl","glb","obj","3mf","svg"]},
                             "part":{"type":"string", **o}, "save_as":{"type":"string", **o}},
                 required=["object_id","format"], **ro),
        ToolSpec(name="project_ports", description="Find the connected project's run commands, running jobs and answering ports before previewing.",
                 parameters={}, required=[], **ro),
        ToolSpec(name="project_run", description="Start a configured server by name. Check project_ports for readiness.",
                 parameters={"command_name": {"type": "string", "description": "Name listed by project_ports"}},
                 required=["command_name"], **side),
        ToolSpec(name="project_stop", description="Stop one job IRIS started in this project.",
                 parameters={"job_id": {"type": "string", "description": "Job id from project_ports"}},
                 required=["job_id"], **side),
        ToolSpec(name="preview_open", description="Open a sandboxed page plate from a project port or HTML file.",
                 parameters=preview_args, required=[], **ro),
        ToolSpec(name="preview_screenshot", description="Check a project port or HTML file, saving its screenshot on the board. Inspect problems before reporting success.",
                 parameters=preview_args, required=[], **ro),
        ToolSpec(name="board_read", description=(
            "Read the project's whiteboard as a map: regions with their plates (address, title, kind, "
            "status, version, made by), links, open comments, the Keel (what waits for the user, the "
            "plan, the dock, views, snapshots), the save state and user_context (what the user selected, "
            "is inside, or sees now). Use it first whenever the request is about the board."),
            parameters={"query": {"type": "string", "description": "Optional words to narrow the map", **o},
                        "elements": {"type": "boolean", "description": "Also list every element type of the board: what it does for the user, its address, your actions on it, and the stage moves that show it on film", **o}},
            parallel_safe=True, **ro),
        ToolSpec(name="board_find", description=(
            "Find plates on the board by words, kind or status. Pages through a big board (offset)."),
            parameters={"query": {"type": "string", "description": "Words in the title or content", **o},
                        "kind": {"type": "string", "enum": kinds, "description": "Only this kind", **o},
                        "status": {"type": "string", "description": "Task status: backlog, in_progress, review, learned", **o},
                        "offset": {"type": "integer", "description": "Skip this many results", **o}},
            parallel_safe=True, **ro),
        ToolSpec(name="board_open", description=(
            "Read a plate and version. For a JS image, follow code_source.code_plate with board_open. "
            "Compare code_version with current_version before patching. Reopen after repair and check "
            "renders[].current, export_pixels or measured loudness before delivery."),
            parameters={"object_id": addr}, required=["object_id"], parallel_safe=True, **ro),
        ToolSpec(name="board_add", description=(
            "Put a new plate on the project board. It lands in its kind's region (build, make, media, run) "
            "and the user sees it at once. Give body (text, markdown, code, HTML, SVG) or file_path (a file "
            "you made, e.g. an exported video or image). For a replayable drawing use kind=image with an SVG "
            "viewBox and up to 32 top-level <g data-layer='name'> groups in painting order. Put all visible "
            "shapes in groups, keep definitions in defs. For paint set data-paint='watercolor' data-wet='0.55' "
            "on the SVG and data-brush='wash' or 'dry' on stroked paths with fill='none' and stroke-width. "
            "Use board_open then board_update for edits. image_export returns reusable media. "
            "Returns the plate address and version."),
            parameters={"kind": {"type": "string", "enum": kinds, "description": "What the plate shows"},
                        "title": {"type": "string", "description": "Plate title, at most 60 characters"},
                        "body": {"type": "string", "description": "The content", **o},
                        "library_id": {"type": "string", "description": "kind=code only. Copy a self-contained board_library code item instead of body, then customize via board_update.", **o},
                        "file_path": {"type": "string", "description": "A file to put on the board instead of body", **o},
                        "links": {"type": "array", "items": {"type": "string"}, "description": "Plate addresses this one came from", **o},
                        "status": {"type": "string", "description": "kind=task only: backlog, in_progress, review, learned", **o}},
            required=["kind", "title"], **ro),
        ToolSpec(name="board_update", description=(
            "Write a new version of a plate (the old version stays in its history). Give body (the whole "
            "new content) or edits (exact old -> new replacements), or a new title or status."),
            parameters={"object_id": addr,
                        "body": {"type": "string", "description": "The whole new content", **o},
                        "edits": {"type": "array", "items": {"type": "object"}, "description": "[{old, new}] exact replacements", **o},
                        "title": {"type": "string", "description": "A new title", **o},
                        "status": {"type": "string", "description": "Task status", **o},
                        "base_version": {"type": "integer", "description": "The version you read (a stale one becomes a branch)", **o}},
            required=["object_id"], **ro),
        ToolSpec(name="board_remove", description=(
            "Take plates off the board. They go to the Removed list; the user can restore them."),
            parameters={"object_ids": {"type": "array", "items": {"type": "string"}, "description": "Plate addresses"}},
            required=["object_ids"], category="board", executor="internal", requires_internet=False,
            permission_tier="side_effect"),
        ToolSpec(name="board_layout", description=(
            "Arrange plates: move (x,y or dx,dy), resize (w,h), fold, unfold, park, unpark, window (own "
            "window), dock, frame (into a frame plate), unframe, link/unlink (to), arrange (a tidy grid). "
            "Refused on a plate the user is dragging."),
            parameters={"action": {"type": "string", "enum": ["move", "resize", "fold", "unfold", "park", "unpark", "window", "dock", "frame", "unframe", "link", "unlink", "arrange"], "description": "What to do"},
                        "object_ids": {"type": "array", "items": {"type": "string"}, "description": "Plate addresses"},
                        "x": {"type": "number", "description": "move: new x", **o}, "y": {"type": "number", "description": "move: new y", **o},
                        "dx": {"type": "number", "description": "move: by dx", **o}, "dy": {"type": "number", "description": "move: by dy", **o},
                        "w": {"type": "number", "description": "resize: width", **o}, "h": {"type": "number", "description": "resize: height", **o},
                        "to": {"type": "string", "description": "link: the target plate", **o},
                        "frame": {"type": "string", "description": "frame: the frame plate", **o},
                        "columns": {"type": "integer", "description": "arrange: columns", **o}},
            required=["action", "object_ids"], **ro),
        ToolSpec(name="board_task", description=(
            "Track work on the board: add a task bead, move one to a status, or close it (learned)."),
            parameters={"action": {"type": "string", "enum": ["add", "move", "close"], "description": "What to do"},
                        "title": {"type": "string", "description": "add: the task", **o},
                        "object_id": {"type": "string", "description": "move/close: the task address", **o},
                        "status": {"type": "string", "description": "move: backlog, in_progress, review, learned", **o}},
            required=["action"], **ro),
        ToolSpec(name="board_comments", description=(
            "Read the comment threads on the board (open ones by default)."),
            parameters={"open_only": {"type": "boolean", "description": "Only open threads (default true)", **o}},
            parallel_safe=True, **ro),
        ToolSpec(name="board_reply", description=(
            "Answer a comment thread on the board. The user sees the answer on the plate and in chat."),
            parameters={"thread_id": {"type": "string", "description": "thread:<id> from board_read or board_comments"},
                        "text": {"type": "string", "description": "Your answer"},
                        "resolve": {"type": "boolean", "description": "Close the thread too", **o}},
            required=["thread_id", "text"], **ro),
        ToolSpec(name="board_comment", description=(
            "Leave a note or a question for the user on a plate."),
            parameters={"object_id": addr, "text": {"type": "string", "description": "The note"},
                        "anchor": {"type": "object", "description": "Where on the plate: {type: region|line|timecode|part|frame, value}", **o},
                        "version": {"type": "integer", "description": "The plate version the note is about (refused if it moved on)", **o}},
            required=["object_id", "text"], **ro),
        ToolSpec(name="board_snapshot", description=(
            "Save a named snapshot of the board, restore one, or undo/redo the last board change."),
            parameters={"action": {"type": "string", "enum": ["save", "restore", "undo", "redo", "list", "restore_version"], "description": "What to do"},
                        "name": {"type": "string", "description": "save: a name", **o},
                        "snapshot_id": {"type": "string", "description": "restore: the snapshot id", **o},
                        "object_id": {"type": "string", "description": "restore_version: the plate", **o},
                        "version": {"type": "integer", "description": "restore_version: the version to bring back", **o}},
            required=["action"], **ro),
        # ── media on the board (video_tools.py): small steps the agent combines ──
        ToolSpec(name="board_library", description=(
            "The studio library - a shelf of tagged, reusable items: motion graphics (kinetic titles, line draws, "
            "counters, callouts, lower thirds - JS on the motion kit), transitions, effects, looks, text styles, "
            "3D scenes, sounds, layouts, 3D materials and lights. Each item has kind, tags, styles, lenses, the tool it feeds and a "
            "ready call (params) with {{slots}}. op=list (kind, tag, lens, q) to browse; op=get id fill={slot: "
            "value} for the ready call; op=save item={id, kind, name, description, tags, styles, lenses, media, "
            "tool, params, slots, notes, parent} to keep what you made so any later piece can build on it. "
            "Items are starting points: change them, combine them, make your own style and save it."),
            parameters={"op": {"type": "string", "enum": ["list", "get", "save"], "description": "list, get or save"},
                        "kind": {"type": "string", "description": "motion, transition, effect, look, text, scene3d, sound, layout, material, light", **o},
                        "tag": {"type": "string", "description": "one tag to filter by", **o},
                        "lens": {"type": "string", "description": "a craft lens to filter by", **o},
                        "q": {"type": "string", "description": "free text search", **o},
                        "id": {"type": "string", "description": "the item (op=get)", **o},
                        "fill": {"type": "object", "description": "slot values for op=get", **o},
                        "item": {"type": "object", "description": "the item to keep (op=save)", **o}},
            required=["op"], parallel_safe=True, **ro),
        ToolSpec(name="board_blueprint", description=(
            "Plan the whole piece before any production tool runs - for any medium the goal needs: a live "
            "UI, a custom motion graphic, board footage, a 3D render, a sound, an image, a page, or a mix. "
            "op=catalog: every media tool with its parameters (plan with the real tools). op=seed: draw a "
            "taste (opening, pacing, palette, type, motion, texture, framing, sound, twist) and a lens per "
            "medium - recorded for the lineage. op=write: the blueprint {goal, audience, concept, design "
            "(the shared system: palette with hex, type with sizes, motion with easing and timing, sound, "
            "camera ... whatever the goal needs). For visual work give design.looks at least two named objects "
            "such as {detail:{background:'#121827',framing:'close'}, overview:{background:'#FAFAF7',framing:'wide'}}. "
            "Set each part's look to a name and use both. Give exploration one concrete sentence per key "
            "(motion_design, effects, transitions, camera, elements, three_d, images_2d, type, sound, library), "
            "including why a dimension may not fit. Include taste, alternatives:[2-3 concepts weighed], features:[{feature, "
            "part, how, before?, result?, caption?, transition? - one moment per key feature. Distinguish what "
            "the audience should understand from the example used to demonstrate it}], parts:[{id, make, media, tools, relationships?:[what stays connected or changes and how to observe it], details:[concrete "
            "specifics - exact words, seconds, hex colours, sizes, positions, easing, transitions, sync "
            "points, tool parameters], check, after:[part ids]}], deliver: the part id that hands it over}. "
            "It is checked against a detail standard (a fix list comes back when a part is vague), stored "
            "as a plate, and its parts become the plan's steps when this step settles; every step builds "
            "to its design system. Write again to revise. op=read: the blueprint. op=diff: the blueprint "
            "against the made video (the export's version, duration, size/fps, loudness, sound cues, "
            "palette, features->parts) as rows - repair the artifact, or write the blueprint again with "
            "the change and a reason."),
            parameters={"op": {"type": "string", "enum": ["catalog", "seed", "write", "revise", "read", "diff"],
                               "description": "What to do"},
                        "blueprint": {"type": "object", "description": "write/revise: the blueprint object", **o},
                        "media": {"type": "array", "items": {"type": "string"},
                                  "description": "seed: the media involved (video, audio, image, page, board) for a lens draw", **o},
                        "seed": {"type": "integer", "description": "seed: reuse a recorded seed", **o},
                        "object_id": {"type": "string", "description": "read/revise/diff: the blueprint plate", **o},
                        "video": {"type": "string", "description": "diff: the video plate (default: the newest)", **o}},
            required=["op"], **ro),
        ToolSpec(name="scene_edit", description=(
            "The 3D scene plate (IRIS Scene - our own engine, three.js, no Blender). op=create {title, size "
            "(landscape, vertical, square, 4k or WxH), seconds, background (#hex or transparent), objects?, lights?, camera?: "
            "{fov, position, target}, environment?, ground?} - a whole scene in ONE call; "
            "op=add {objects:[{id?, shape: box|sphere|cylinder|cone|torus|torusknot|plane|capsule|ring|"
            "icosahedron|dodecahedron|octahedron|text|image|model|character|creature|vessel|lathe|extrude|tube|blob, size (box [width, height, depth]; "
            "cylinder [top radius, bottom radius, height]; sphere [radius]; cone [radius, height]; plane [width, height]; "
            "vessel [top radius, foot radius, height]), material: {color, metalness, roughness, "
            "emissive, emissive_intensity, opacity, wireframe, flat}, position [x,y,z], rotation [x,y,z] "
            "(degrees), scale [x,y,z] (for uniform half size use [0.5,0.5,0.5]), "
            "parent, text (text panel), image (image_export media or file, unlit on image panels or a lit texture "
            "on mesh primitives like sphere, box and cylinder). image and height_map accept image_export's plate "
            "address to pin pixels and track revisions. A cup, drinking glass, bowl or vase with or without a drink is ONE "
            "vessel: {shape: vessel, size, fill: 0..1, liquid: {color, clear}} - no material = clear glass, no liquid "
            "colour = water; {preset: ceramic} with liquid {color: '#3b2314'} = a mug of coffee. "
            "MODEL what a plain body cannot show: lathe {profile: [[radius, y], ...] bottom to top, smooth} turns a half "
            "outline: towers, roofs, domes, bottles, wheels; extrude {outline: [[x, y], ...], depth, bevel, smooth, holes} "
            "cuts a thick shape with soft edges: doors, arches, sails, leaves, stars; tube {path: [[x, y, z], ...], radius, "
            "radius_end, closed} bends and tapers: branches, ropes, tails, arms; blob {balls: [[x, y, z, r] or [x, y, z, rx, "
            "ry, rz], ...], blend: 0..1} melts forms into ONE smooth body: animals, clouds, tree crowns; box takes bevel for "
            "round edges; any of them takes copies: [[x, y, z, turn?, scale?], ...] (one object, up to 2000 places: trees, "
            "stones, battlements, stars) and material.fade: ['#foot', ..., '#top'] (a painted colour change upwards). "
            "cut: [{by: cutter_id, op: subtract|join|intersect}] combines closed solids. Place a static cutter under the same parent, it is hidden. For arches subtract deep extrudes with bevel 0. "
            "On a source add flame:{size:0.3,from:[0,0.5,0]} or smoke:{kind:smoke|steam|fog,from:[0,1,0],amount:24,size:1,rise:2,drift:[1,0,0],color:'#bebebe',volume:true}. Local origin, volume for closeups. "
            "Water plane water:{size:[12,8],waves:0.1,level:0,edge:1} faces up automatically. Optional edge is rim height. No breaking waves. On a vessel use fill:0.7 and water:{waves:0} for a glass. floats:true on a boat (y offset), key a falling sphere through level for ripples and spray. "
            "cloth on a plane: {pins:['left'], wind:[12,0,4], stiffness:0.85} for a flag, pins:['top'] for a curtain or [] to drape over a box. Pins can be [u,v] from the top left. Use 4-32 segments. "
            "Sculpt one mesh with strokes. On update use {id,stroke:{at:[x,y,z],normal:[x,y,z],radius:0.25,strength:0.3,mode:push|pull|smooth|flatten|pinch,mirror:true}} in local units to append without replacing earlier work. stroke:'undo' removes one. "
            "taper: width of the top against the foot; bulge: pushes the middle out (a sail full of wind, on a thin box with bevel). "
            "Never guess where a curved surface is: stick {to: body id, side: front|back|left|right|top|bottom, at: [x, y] seen "
            "from that side, out} puts an eye, a button, a lamp or a window ON it, facing outwards; side top without out STANDS it there upright (a cup on a table, a tree on a hill); a tube with stick follows "
            "the surface point by point (a mouth, a vine, a seam). "
            " Check board_open textures. To refresh, export the updated "
            "design then scene_edit op=update set the same field to the new export plate. "
            "On mesh primitives normal_map (tangent-space RGB, normal_strength 0..10) and roughness_map "
            "(green channel multiplied by material roughness) also take image_export plates or media. "
            "detail_repeat (0 off, up to 64 tiles per UV axis) adds procedural grain, cavity shading "
            "and missing normal/roughness maps. Set normal_strength for relief. "
            "On mesh primitives material roughness, metalness, clearcoat and clearcoat_roughness are 0..1. "
            "A real surface: material={preset: 'oak'} (or just 'oak'). Exact shelf IDs include oak, worn-wood, "
            "brick, rock (stone), concrete, plaster, painted-metal, leather, velvet, satin-cloth, ceramic, glass, "
            "tinted-glass, copper, chrome, gold, brushed-steel, grass, sand. Use board_library op=list kind=material "
            "for more. These also work on a model and as ground. It is a recipe: "
            "override color (PAINT: covers the surface's own picture, its relief stays), tint (the colour it has on "
            "average, with its own light and dark kept), tile (width of one tile in scene units), rotate, roughness, normal_strength, relief, clearcoat, "
            "transmission, ior, thickness, attenuation_color, sheen, iridescence, anisotropy, reflection, and maps={color, normal, "
            "roughness, ao, metalness, height: your media: or plate, or 'none'}. Draw or edit a map with image_edit or a "
            "code plate, then keep your version with board_library op=save kind=material. "
            "Update only changed material fields, e.g. set:{material:{clearcoat:1}} preserves the base color. "
            "On shape=plane use height_map (grayscale media), "
            "relief (local Z units, default .2), segments (2..512) for editable displacement. "
            "Use a separate unlit pigment map as image. model: src (a media: name or "
            "file - glb, gltf, fbx, obj, stl, ply, dae, usdz, 3mf; format when the name has no extension), fit "
            "(scale its largest side to this), clip (an animation name or index it plays), anim_speed; character: a "
            "rigged figure - height (1.8), build slim|regular|strong, head (scale), hair none|short|long|bun, colors "
            "{skin, hair, shirt, pants, shoes}, clip idle|walk|run|wave|point|talk|cheer|sit, anim_speed (its bones and "
            "clip export to glb); creature: ONE skinned surface on a rig of any kind - rig humanoid|quadruped|bird|serpent|"
            "tentacle|custom (custom: bones [{name, parent, pos, dir, len, r, shape}] + clips_def {name: {T, bones: "
            "{bone: [[x,y,z deg] ...]}}}), height, build, length, segments, arms, skin {color, texture}, clothes "
            "[{type shirt|longsleeve|jacket|pants|shorts|skirt|dress|shoes|gloves|hat|glasses|cape|collar|saddle|coat, "
            "color, texture, color2}], expression neutral|smile|sad|surprised|angry|talk|sleepy|wink, face_keys "
            "{smile|open|blink|brow_up|brow_angry|brow_sad|wink: [[t, v] ...]}, clip, or clips [{clip, weight, mask "
            "upper|lower|[bones]}] + blend_keys {clip: [[t, w] ...]} to blend, retarget {src: a Mixamo fbx / glb, clip} "
            "to play its animation on this rig, surface sculpt (one smooth skin per limb, default)|parts, face_scale "
            "0.5-2 (bigger face for wide shots). Textures for any material: texture plain|skin|fabric|denim|knit|plaid|"
            "stripes|dots|leather|fur|scales|wood|marble|metal|camo|checker (+ color2, scale). spin: {axis, turns}, "
            "float: {amp, period}, keys: {position|rotation|scale: [[t, [x,y,z]], ...], opacity: [[t, v], "
            "...]}, ease}], lights:[{type: ambient|hemisphere|directional|point|spot, color, intensity, "
            "position, target, shadow}], rigs:[{bones: [lengths], base, thickness, color, angles: [[t, "
            "[deg per bone]]], ik: {target: [x,y,z] or keys}}]}; op=update {id, set:{...}}; op=remove {id}; "
            "op=camera {fov, position, target, orbit: {turns, radius, height, start_deg}, keys}; "
            "op=settings {seconds, background, environment, fog, ground: {color, shadow}, size}."),
            parameters={"op": {"type": "string", "enum": ["create", "add", "update", "remove", "camera", "settings"],
                               "description": "What to do"},
                        "object_id": {"type": "string", "description": "The scene plate (not for create)", **o},
                        "base_version": {"type": "integer", "description": "Scene revision read. Reopen if stale. Stop on a branch.", **o},
                        "title": {"type": "string", "description": "create: the plate title", **o},
                        "size": {"type": "string", "description": "landscape, vertical, square, 4k or WxH", **o},
                        "environment": {"type": "string", **o,
                                        "description": "Scene create/settings: none, studio, a shelf light (studio-softbox, studio-window, fireplace, sunset, city-night, moonlight, overcast, sunny), project .hdr path or board media: for panorama lighting. Use 2:1 Radiance up to 4096x2048 and 32 MiB. Compare the same still_at. Metal, glass and gloss need one."},
                        "environment_intensity": {"type": "number", "description": "0..10, default 1", **o},
                        "environment_rotation": {"type": "number", "description": "turn the light, degrees", **o},
                        "environment_show": {"description": "true shows the panorama as the backdrop; 0..1 blurs it", **o},
                        "exposure": {"type": "number", "description": "0.05..10, default 1", **o},
                        "tone": {"type": "string", "description": "filmic (default with a shelf light) or none", **o},
                        "ground": {"description": "floor: {color}, or a material recipe {material: {preset: 'concrete', tile: 2}}", **o},
                        "contact_shading": {"type": "boolean", **o,
                                            "description": "Scene create/settings: darken nearby visible surfaces with GTAO. Check contact edges and motion. Off by default."},
                        "seconds": {"type": "number", "description": "the scene's length", **o},
                        "background": {"type": "string", "description": "#hex or transparent", **o},
                        "objects": {"type": "array", "items": {"type": "object"}, "description": "add/create: objects. update: [{id: 'box', position: [0,1,0]}, ...] changes several at once", **o},
                        "lights": {"type": "array", "items": {"type": "object"}, "description": "add/create lights. Soft shadows in a final still: type area, position, target, size [width,height], intensity. Update: [{id: 'key', intensity: 2}]. Put fields beside id.", **o},
                        "camera": {"type": "object", "description": "create/update: {fov, position, target, orbit, keys}", **o},
                        "rigs": {"type": "array", "items": {"type": "object"}, "description": "add: bone chains", **o},
                        "id": {"type": "string", "description": "update/remove: the object, light or rig id", **o},
                        "set": {"type": "object", "description": "update: the fields to change", **o},
                        "orbit": {"type": "object", "description": "camera: a turntable orbit", **o},
                        "keys": {"type": "object", "description": "camera: position/target/fov keys", **o},
                        "position": {"type": "array", "items": {"type": "number"}, "description": "camera: [x,y,z]", **o},
                        "target": {"type": "array", "items": {"type": "number"}, "description": "camera: look at [x,y,z]", **o},
                        "fov": {"type": "number", "description": "camera: field of view", **o},
                        "ground": {"type": "object", "description": "settings: a floor that takes shadows", **o},
                        "fog": {"type": "object", "description": "settings: {color, near, far}", **o}},
            required=["op"], **ro),
        ToolSpec(name="scene_render", description=(
            "Film a 3D scene plate frame-exact: a clip (mp4, or a transparent mov to lay over video) or one "
            "still (still_at seconds -> PNG). Returns a media name for video_edit (a shot) or layer_add "
            "(type clip / image) and an inspection frame. Check inspection.peak for sampled texture "
            "magnification at xy and time, then examine image_path. Unmeasured detail needs manual review. "
            "board_open reports whether inspection still matches the scene. Production and master hold "
            "failed checks for review and never replace existing files. Inspect the result visually."),
            parameters={"object_id": {"type": "string", "description": "The scene plate"},
                        "stage": {"type": "string", "enum": ["draft", "preview", "production", "master"],
                                  "description": "Half-size draft, native preview (default), checked production or lossless MOV master. Stills are PNG.", **o},
                        "seconds": {"type": "number", "description": "Length (default: the scene's)", **o},
                        "still_at": {"type": "number", "description": "One picture at this time instead of a clip", **o},
                        "quality": {"type": "string", "enum": ["fast", "final"],
                                    "description": "Fast for previews and clips. Final for bounced light and glass on a still_at frame.", **o},
                        "transparent": {"type": "boolean", "description": "Keep alpha (for a layer)", **o},
                        "save_as": {"type": "string", "description": "Also save as this file in the project", **o}},
            required=["object_id"], long_running=True, **ro),
        ToolSpec(name="scene_export", description=(
            "Export a 3D scene plate as a file another app opens: glb (default; with the models' animations), "
            "gltf, obj, stl, ply or usdz. Blender, game engines and AR viewers open them; Blender's own .blend "
            "is not written - Blender imports the glb."),
            parameters={"object_id": {"type": "string", "description": "The scene plate"},
                        "format": {"type": "string", "enum": ["glb", "gltf", "obj", "stl", "ply", "usdz"],
                                   "description": "The file format", **o},
                        "save_as": {"type": "string", "description": "Also save as this file in the project", **o}},
            required=["object_id"], long_running=True, **ro),
        ToolSpec(name="craft_guide", description=(
            "The craft notebook for a medium - video, audio, image, page, scene (3D), board: a GLOSSARY of every "
            "artist's terms in families (editing, camera moves, motion design, kinetic type, effects, colour, "
            "story, sound design, lighting, rigging ... - each term with the tool or library item that realizes "
            "it; terms are ingredients, not rules), a toolbox, named lenses (styles like product-minimal, "
            "launch-friendly, vlog, podcast, music-video, gaming-hype, cinematic-trailer, social-short ...: what "
            "each feels like and which levers make that feeling) and a critique to judge the result. Lenses are "
            "SEEDS: blend them, invert them, or invent your own when the work asks. Read it before you make "
            "anything with a style; give lens=<name> for one lens in full."),
            parameters={"medium": {"type": "string", "description": "video, audio, image, page, scene (3D) or board"},
                        "topic": {"type": "string", "description": "One glossary family in full (its terms, each with how to realize it)", **o},
                        "lens": {"type": "string", "description": "One lens in full (from the medium's list)", **o}},
            required=["medium"], parallel_safe=True, **ro),
        ToolSpec(name="video_review", description=(
            "A demanding creative director reviews a video plate and pushes it past generic: scores for hook, "
            "motion, content (what the filmed board actually showed), layers, sources (how many plates/workshops "
            "built it), rhythm, transitions, sound, style and length for its purpose, an ambition level "
            "(generic / solid / rich), and notes - each a finding with a provocation to push. With an export, "
            "also a contact sheet of its frames to look at (vision=true asks the vision model too). Review, push "
            "the weakest area, review again."),
            parameters={"object_id": {"type": "string", "description": "The video plate"},
                        "purpose": {"type": "string", "description": "promo, social, trailer, explainer, music-video, podcast, vlog", **o},
                        "vision": {"type": "boolean", "description": "Also ask the vision model about the frames", **o}},
            required=["object_id"], parallel_safe=True, long_running=True, **ro),
        ToolSpec(name="board_verdict", description=(
            "Record the USER's verdict on an output they judged - good, mixed or bad, with their note. Only "
            "from the user's own words, never your own opinion: it is the evidence that lets a good result be "
            "reused and iterated on."),
            parameters={"object_id": {"type": "string", "description": "The plate the user judged (an export)"},
                        "verdict": {"type": "string", "enum": ["good", "mixed", "bad"], "description": "The user's verdict"},
                        "note": {"type": "string", "description": "What the user said", **o}},
            required=["object_id", "verdict"], **ro),
        ToolSpec(name="board_view", description=(
            "Take a PNG picture of the real board as the user sees it, after optional stage moves "
            "[{do, arg}]: fit, region (build/make/media/run), frame ([obj:..]), reveal (obj:..), zoom "
            "(0.22-1.6), pan ([dx, dy] screen fractions), inside, fill, out, select, thread, keel. Returns "
            "image_path to look at and a media: name."),
            parameters={"moves": {"type": "array", "items": {"type": "object"}, "description": "[{do, arg}] stage moves before the picture", **o},
                        "shots": {"type": "array", "items": {"type": "object"}, "description": "Several pictures in ONE call: [{name, moves, save_as}]", **o}},
            long_running=True, **ro),
        ToolSpec(name="board_film", description=(
            "Film the REAL board of this project as a clip (the product itself, live). Each move runs at "
            "its time: [{at, do, arg}]. Moves: fit, region (build/make/media/run), frame ([obj:..]), reveal "
            "(obj:..), zoom (0.22 far .. 1.6 near), pan ([dx, dy] screen fractions), inside (obj:..), fill (obj:..), out, select ([obj:..]), "
            "thread (thread:..), xur (obj:..), narrate (text), keel (true/false), pace (camera speed: 0.03 "
            "slow cinematic .. 0.16 normal .. 0.4 snappy), pointer (obj:.. or [x,y] 0..1: a demo cursor "
            "glides there), click (pointer only), hidePointer, clear, wait. Rehearsal actions use a private board: "
            "drag/resize {target,dx,dy,seconds} signed viewport fractions, edit {target,body}, comment {target,text}, "
            "connect {target,to}, accept (review status), undo, run (sandboxed page only). start = the first framing (a move or "
            "{do,arg}), chrome=false hides the header. Give camera moves about 1.5-3 s each. The film shows what is "
            "ON the board: an empty region films as empty field (board_read empty_regions) - put the plates you "
            "want to show there first (board_add), or record yourself building them (board_record). Returns tracks: "
            "real plate [x0,y0,x1,y1] boxes in 0..1 screen space over time - use them for SVG callouts/traces, "
            "not guessed coordinates. pointer with an object id follows the plate"),
            parameters={"seconds": {"type": "number", "description": "Clip length, 1-60"},
                        "targets": {"type": "array", "items": {"type": "string"}, "description": "Track these plate ids at higher frequency for attachments, up to 16", **o},
                        "moves": {"type": "array", "items": {"type": "object", "properties": {
                                      "at": {"type": "number", "description": "Seconds into the clip"},
                                      "do": {"type": "string", "description": "The move: fit, region, frame, reveal, zoom, inside, fill, out, select, thread, xur, narrate, keel, pace, pointer, click, hidePointer, clear, wait"},
                                      "arg": {"description": "Its argument: a plate address, a region, a scale, text, true/false"}},
                                      "required": ["at", "do"]},
                                  "description": 'Timed moves, e.g. [{"at":0,"do":"region","arg":"build"},{"at":2,"do":"inside","arg":"obj:..."},{"at":5,"do":"out"}]'},
                        "start": {"type": "string", "description": "First framing: fit (default), none, or a move name", **o},
                        "pace": {"type": "number", "description": "Camera speed for the take (default 0.16)", **o},
                        "chrome": {"type": "boolean", "description": "Show the hub header (default true)", **o},
                        "size": {"type": "string", "enum": ["landscape", "vertical", "square"], "description": "Frame shape", **o}},
            required=["seconds", "moves"], long_running=True, **ro),
        ToolSpec(name="board_record", description=(
            "Record the live board WHILE you work on it: action=start, then do the board work (board_add, "
            "board_layout, ...) - every change plays on the stage as it happens (plates arriving, your light "
            "moving, the narration line) - then action=stop returns the clip (media:, file). Authentic "
            "footage of IRIS at work. One recording at a time; board_view/board_film wait for its stop."),
            parameters={"action": {"type": "string", "enum": ["start", "stop"], "description": "start or stop"},
                        "pace": {"type": "number", "description": "Camera speed (default 0.16)", **o},
                        "chrome": {"type": "boolean", "description": "Show the hub header (default true)", **o},
                        "size": {"type": "string", "enum": ["landscape", "vertical", "square"], "description": "Frame shape", **o}},
            required=["action"], long_running=True, **ro),
        ToolSpec(name="video_graphic", description=(
            "Film ANY animation you write as a self-contained HTML page: CSS @keyframes/transitions (stepped "
            "exactly frame by frame) or window.render(t) drawing on a canvas/SVG. transparent=true (default) "
            "keeps the page background see-through for overlays (logos, callouts, charts, kinetic type, "
            "shapes, particles). No network: use inline SVG and data: URLs. Returns a media: clip."),
            parameters={"html": {"type": "string", "description": "The full HTML page instead of a code plate", **o},
                        "object_id": {"type": "string", "description": "JS code plate with window.render(t), iris.layer and THREE. Create the renderer once and reuse it.", **o},
                        "seconds": {"type": "number", "description": "Length, up to 30"},
                        "transparent": {"type": "boolean", "description": "See-through background (default true)", **o},
                        "size": {"type": "string", "description": "Match the plate with even WxH (256..4096), landscape, vertical, square or 4k", **o}},
            required=["seconds"], long_running=True, **ro),
        ToolSpec(name="video_text", description=(
            "Animated text with a see-through background, ready to overlay. style: headline, kinetic (word "
            "by word), typewriter, counter (counts up to the number in text), lower (lower third), callout, "
            "label, subtitle. animation: rise, fade, scale, slide, blur, none. position: center, left, "
            "bottom, bottom-left, top, top-left."),
            parameters={"text": {"type": "string", "description": "The words (or the number for counter)"},
                        "style": {"type": "string", "enum": ["headline", "lower", "kinetic", "typewriter", "label", "counter", "callout", "subtitle"], "description": "Style"},
                        "sub": {"type": "string", "description": "A smaller second line", **o},
                        "kicker": {"type": "string", "description": "A small label above", **o},
                        "animation": {"type": "string", "description": "How it enters", **o},
                        "position": {"type": "string", "description": "Where on the frame", **o},
                        "seconds": {"type": "number", "description": "Length (default 4)", **o},
                        "accent": {"type": "string", "description": "Accent color #rrggbb", **o},
                        "color": {"type": "string", "description": "Text color #rrggbb", **o},
                        "size_px": {"type": "integer", "description": "Font size", **o}},
            required=["text", "style"], long_running=True, **ro),
        ToolSpec(name="video_card", description=(
            "A full-frame card clip in the IRIS look (ink field, glow, dust): style title, feature or end."),
            parameters={"style": {"type": "string", "enum": ["title", "feature", "end"], "description": "Which card"},
                        "headline": {"type": "string", "description": "The big line"},
                        "sub": {"type": "string", "description": "One supporting sentence", **o},
                        "kicker": {"type": "string", "description": "A small label above the headline", **o},
                        "seconds": {"type": "number", "description": "Length, 1.5-12 (default 4)", **o},
                        "accent": {"type": "string", "description": "Accent color #rrggbb", **o}},
            required=["style", "headline"], long_running=True, **ro),
        ToolSpec(name="video_voice", description=(
            "Speak one voice-over line in IRIS's voice. Returns a media: audio name and its seconds - the "
            "shot it goes on must be at least that long."),
            parameters={"text": {"type": "string", "description": "The words (one or two sentences)"}},
            required=["text"], long_running=True, **ro),
        ToolSpec(name="video_music", description=(
            "Make a music bed of the given length (no license needed): ambient (soft pad), pulse (pad + soft "
            "beat, tech product), cinematic (low swell), bright (major, light beat). Ducked under the voice."),
            parameters={"seconds": {"type": "number", "description": "Length: the video's total_seconds"},
                        "mood": {"type": "string", "enum": ["ambient", "pulse", "cinematic", "bright"], "description": "Mood", **o},
                        "bpm": {"type": "integer", "description": "Beat for pulse/bright (60-160)", **o}},
            required=["seconds"], long_running=True, **ro),
        ToolSpec(name="video_sound", description=(
            "A sound effect: whoosh (camera move / transition), swipe, riser (build-up), impact (reveal), "
            "tick, chime. Place it with video_edit op=audio_add at the moment."),
            parameters={"kind": {"type": "string", "enum": ["whoosh", "riser", "impact", "tick", "chime", "swipe"], "description": "Which sound"},
                        "seconds": {"type": "number", "description": "Length (a default fits each)", **o}},
            required=["kind"], **ro),
        ToolSpec(name="video_import", description=(
            "Bring the user's own image, video or audio file (a path in the project or one the user gave) "
            "into the board's media, to use in a video. It also gets its own plate on the board."),
            parameters={"path": {"type": "string", "description": "The file"},
                        "title": {"type": "string", "description": "Its plate title", **o},
                        "plate": {"type": "boolean", "description": "Also show it as a plate on the board (default true)", **o}},
            required=["path"], **ro),
        ToolSpec(name="video_beats", description=(
            "Listen to a music track: tempo (bpm), beat and bar times, sections (quiet / build / full), "
            "drops, and promo_windows (for a 15/30/45/60 s cut: where to start the music so a drop lands a "
            "third in). The video's length comes from its content, never from the track."),
            parameters={"media": {"type": "string", "description": "A media: track", **o},
                        "object_id": {"type": "string", "description": "An audio plate", **o},
                        "from": {"type": "number", "description": "Only beats after this second", **o},
                        "to": {"type": "number", "description": "Only beats before this second", **o}},
            parallel_safe=True, **ro),
        ToolSpec(name="video_edit", description=(
            "The video plate and its edit program; one edit per call, each a new version the user can undo. "
            "op=create (title, size landscape/vertical/square/4k, fps). op=read: the program as structure plus "
            "resolved shots, transition-adjusted cuts, layer lifetimes and beat offsets. Settings, layers, "
            "overlays, audio, subtitles and music stay visible (video_inspect reads the rendered file). op=storyboard: one labelled frame per shot, tiled, "
            "from the sources - a cheap look at the whole cut before any render. op=preview: render the "
            "COMPOSITE at chosen times (at=[seconds], up to 4) - overlays, layers and text included - one "
            "frame each, without a full export. Main track: add (clip; in/out or "
            "seconds for a still; index), update (index + fields), remove, move (index, to). Item fields: "
            "freeze (hold the frame at in for this shot), speed (0.1-8), reverse, motion {from:{zoom,x,y}, to:{zoom,x,y}, ease: linear/in/out/inout} "
            "(a camera push/pan inside the shot; zoom 1-4, x/y the center 0..1), color {brightness, contrast, "
            "saturation, gamma, temperature, grade: teal_orange/warm/cool/mono/vintage/punch/film/neon/soft, "
            "vignette 0-1, grain, blur, sharpen}, effects [punch (zoom hit on every beat), shake, glitch (RGB split on "
            "beats), flash (white hit on bars), chroma, drift (slow camera float)], beats (the shot's length in "
            "beats of the music; transition overlaps move the resolved cut - check resolved.cuts), transition {kind, dur} INTO the item (cut, fade, fadeblack, "
            "fadewhite, dissolve, smoothleft/right/up/down, slideleft.., wipeleft.., circleopen, circleclose, "
            "zoomin, hblur, pixelize, radial, squeezeh, coverleft, revealleft ...), caption {headline, sub, "
            "kicker, style, position} (a text layer for the shot), voice (media: line), voice_at. Overlay "
            "track: overlay_add (clip, at, in/out or seconds, top-left x,y default 0, w,h default 1 each in frame fractions, opacity, "
            "fade_in, fade_out, keys {x|y: [[t, v], ...]} to move it), overlay_update, overlay_remove. "
            "Sound: audio_add (src, at, in, out, gain_db, fade_in, fade_out), audio_update, audio_remove; "
            "music (music, gain_db, duck). Words: subtitle_add (text, t0, t1), subtitle_remove. "
            "transition (the default for all cuts), settings (size, fps, lufs, fade {in,out}, background, look: tech / "
            "energetic / cinematic / clean = grade + effects + caption motion + transitions + cut sounds for the "
            "whole video; a shot's own settings win). Captions animate (caption.animation: rise, fade, scale, slide, "
            "blur; caption.style kinetic or typewriter for word motion) - a caption is its own text LAYER. LAYERS: every "
            "picture element is its own layer above the shots, with its own time and look: layer_add {type: text | "
            "image | shape | html, at + length (seconds on the video, may span shots) or on: a shot id (starts WITH "
            "the shot and lasts as long; at starts it later; an explicit length may extend across cuts), "
            "x, y (centre 0..1), "
            "w, h, keys {x|y|scale|rotation|opacity: [[t, v, ease]]}, enter/exit {anim: fade, rise, drop, "
            "slide-left, slide-right, scale, blur, pop, wipe; dur}, effects {blur, shadow, glow, brightness, "
            "contrast, saturate, hue, glitch, chroma}, blend: normal | screen | add | multiply | overlay | lighten | "
            "darken; text: text, sub, kicker, style {size, weight, color, align, font, bg, radius, pad}; image: src "
            "(media:), fit; shape: shape rect | circle | line | arrow | underline, fill, stroke, stroke_w; html: an "
            "HTML fragment}, layer_update (layer: l3 + fields), layer_remove, layer_move (to = z-order). MANY "
            "one continuous html layer can carry one animation across cuts. MANY "
            "edits in ONE call: items=[{clip, seconds, caption, motion, transition, ...}] (adds shots in order), "
            "overlays=[...], sounds=[{src, at, ...}], subtitles=[{text, t0, t1}]. Returns the program with "
            "total_seconds, warnings and problems to fix."),
            parameters={"op": {"type": "string", "description": "The edit (see the description)"},
                        "object_id": {"type": "string", "description": "The video plate (not for create)", **o},
                        "title": {"type": "string", "description": "create: plate title", **o},
                        "size": {"type": "string", "description": "create/settings: landscape, vertical, square, 4k", **o},
                        "fps": {"type": "integer", "description": "create/settings: frames per second", **o},
                        "clip": {"type": "string", "description": "A media: clip, image or graphic, or a plate reference obj:<id>@v<n>#<layer> (@v and #layer optional)", **o},
                        "attach": {"type": "object", "description": "overlay_add/update: {shot: shot id, target: tracked plate id, anchor:[u,v], pivot:[u,v], offset:[dx,dy]}. Normalized subject point, overlay point and output fractions. Set at and length inside the shot.", **o},
                        "source_sha256": {"type": "string", "description": "Bind video_graphic source.sha256 on clip add/update, including overlays. For revisions use op=source, edit HTML, video_graphic then replace only that use.", **o},
                        "group": {"type": "string", "description": "op=source: items or overlays, with index, reads original HTML", **o},
                        "offset": {"type": "integer", "description": "op=source: next_offset from previous page", **o},
                        "src": {"type": "string", "description": "audio_add: a media: sound or obj:<id>@v<n> (@v optional)", **o},
                        "index": {"type": "integer", "description": "Item / overlay / audio / subtitle position", **o},
                        "to": {"type": "integer", "description": "move: new position", **o},
                        "in": {"type": "number", "description": "Start inside the media, seconds", **o},
                        "out": {"type": "number", "description": "End inside the media, seconds", **o},
                        "seconds": {"type": "number", "description": "A still's length", **o},
                        "at": {"description": "Overlay/audio start on the video timeline; preview: a second or a list of seconds", **o},
                        "speed": {"type": "number", "description": "Playback speed", **o},
                        "reverse": {"type": "boolean", "description": "Play backwards", **o},
                        "motion": {"type": "object", "description": "{from:{zoom,x,y}, to:{zoom,x,y}, ease}", **o},
                        "color": {"type": "object", "description": "Color and effects", **o},
                        "transition": {"type": "object", "description": "{kind, dur} into this item", **o},
                        "caption": {"type": "object", "description": "{headline, sub, kicker, style, position}", **o},
                        "voice": {"type": "string", "description": "A media: line from video_voice", **o},
                        "voice_at": {"type": "number", "description": "Seconds into the shot the voice starts", **o},
                        "x": {"type": "number", "description": "Overlay left, 0..1", **o}, "y": {"type": "number", "description": "Overlay top, 0..1", **o},
                        "w": {"type": "number", "description": "Overlay width, 0..1", **o}, "h": {"type": "number", "description": "Overlay height, 0..1", **o},
                        "keys": {"type": "object", "description": "Overlay keyframes {x|y: [[t, v]]}", **o},
                        "opacity": {"type": "number", "description": "Overlay opacity 0..1", **o},
                        "fade_in": {"type": "number", "description": "Fade in seconds", **o},
                        "fade_out": {"type": "number", "description": "Fade out seconds", **o},
                        "gain_db": {"type": "number", "description": "Level in dB", **o},
                        "text": {"type": "string", "description": "subtitle_add: the words", **o},
                        "t0": {"type": "number", "description": "subtitle start", **o}, "t1": {"type": "number", "description": "subtitle end", **o},
                        "kind": {"type": "string", "description": "transition: the default kind; audio_add: 'voice' for narration (ducks the bed)", **o},
                        "dur": {"type": "number", "description": "transition seconds", **o},
                        "music": {"type": "string", "description": "music: a media: bed (empty removes it); with in = where in the track it starts", **o},
                        "duck": {"type": "boolean", "description": "music: lower it under the voice (default true)", **o},
                        "lufs": {"type": "number", "description": "settings: loudness target (default -14)", **o},
                        "background": {"type": "string", "description": "settings: color behind see-through shots #rrggbb", **o},
                        "look": {"type": "string", "description": "settings: tech, energetic, cinematic or clean", **o},
                        "freeze": {"type": "boolean", "description": "Hold one video frame at in for out minus in seconds. Requires speed 1 and forward playback.", **o},
                        "looks": {"type": "object", "description": "settings: named looks for shots, {name: {grade, contrast, vignette, ...}}", **o},
                        "effects": {"type": "array", "items": {"type": "string"}, "description": "Shot effects: punch, shake, glitch, flash, chroma, drift", **o},
                        "fx": {"type": "object", "description": "audio_add / audio_update / music: sound effects - reverb 0..1, echo {delay_ms, decay}, eq {low_db, mid_db, high_db}, highpass Hz, lowpass Hz, compress ratio, pitch semitones, telephone, chorus, reverse, width", **o},
                        "beats": {"type": "number", "description": "The shot's length in beats of the music", **o},
                        "fade": {"type": "object", "description": "settings: {in, out} seconds of picture fade", **o},
                        "items": {"type": "array", "items": {"type": "object"}, "description": "Many shots in one call, each like op=add", **o},
                        "overlays": {"type": "array", "items": {"type": "object"}, "description": "Many overlays in one call", **o},
                        "sounds": {"type": "array", "items": {"type": "object"}, "description": "Many audio clips in one call", **o},
                        "subtitles": {"type": "array", "items": {"type": "object"}, "description": "Many subtitles in one call", **o},
                        "layers": {"type": "array", "items": {"type": "object"}, "description": "Many layers in one call, each like op=layer_add", **o},
                        "layer": {"type": "string", "description": "layer_update/remove/move: the layer id (l3)", **o},
                        "type": {"type": "string", "description": "layer_add: text, image, shape or html", **o},
                        "on": {"type": "string", "description": "layer_add: the shot id it rides on (s2); starts with the shot unless at is given", **o},
                        "length": {"type": "number", "description": "layer_add: seconds", **o},
                        "enter": {"type": "object", "description": "layer: {anim, dur}", **o},
                        "exit": {"type": "object", "description": "layer: {anim, dur}", **o},
                        "blend": {"type": "string", "description": "layer: blend mode", **o},
                        "style": {"type": "object", "description": "text layer style", **o},
                        "shape": {"type": "string", "description": "shape layer: rect, circle, line, arrow, underline", **o},
                        "fill": {"type": "string", "description": "shape color, e.g. #0b3d2e", **o},
                        "stroke": {"type": "string", "description": "shape outline color", **o},
                        "stroke_w": {"type": "number", "description": "outline px", **o},
                        "radius": {"type": "number", "description": "corner px", **o},
                        "fit": {"type": "string", "description": "image: cover or contain", **o},
                        "at_offset": {"type": "number", "description": "layer with on: seconds into the shot", **o},
                        "src": {"type": "string", "description": "image layer: media: or obj:<id>@v<n>#<layer> (@v and #layer optional)", **o},
                        "html": {"type": "string", "description": "html layer fragment", **o},
                        "sub": {"type": "string", "description": "text layer second line", **o},
                        "kicker": {"type": "string", "description": "text layer small label", **o}},
            required=["op"], **ro),
        ToolSpec(name="video_export", description=(
            "Render a video plate's program to an MP4 (H.264 + AAC) in the user's Videos/IRIS folder and put it "
            "on the board as a playable plate. draft=true is fast and small for a check. Verifies length, "
            "audio, loudness and black picture; returns the path, problems, and frame pictures (image_path) "
            "to look at before you tell the user it is done."),
            parameters={"object_id": {"type": "string", "description": "The video plate"},
                        "name": {"type": "string", "description": "File name (default: the plate title)", **o},
                        "draft": {"type": "boolean", "description": "A quick low-resolution check render", **o},
                        "purpose": {"type": "string", "description": "promo, social, trailer, explainer, music-video, podcast, vlog", **o}},
            required=["object_id"], long_running=True, **ro),
        ToolSpec(name="image_edit", description=(
            "For procedural art board_add kind=code with JavaScript window.render=t=>{const c=iris.layer('Sky'); "
            "/* draw with c.getContext('2d') or new THREE.WebGLRenderer({canvas:c,alpha:true,preserveDrawingBuffer:true}) */}. "
            "For painted detail const n=iris.noise(7); iris.paint('Ink',(u,v)=>[255*n(u*8,v*8,5),40,80,255]) "
            "uses normalized coordinates and RGB(A) bytes. Then image_edit op=from_code object_id=code plate "
            "size=landscape time=seconds. Create named canvases back to front. Extend the background under "
            "shared edges and antialias the foreground only. Canvas size is "
            "iris.width/height, offline Three.js. Edit the source then op=rebuild object_id=image plate to keep transforms. "
            "A layered design plate (a poster, banner, thumbnail, social post, slide, mockup) - like a "
            "Photoshop/Figma frame. op=create (title, size: square, portrait, story, landscape, poster, banner, "
            "thumbnail, og, or [w, h]; bg: a color or {gradient: [c1, c2], angle, radial}). To split static "
            "HTML into editable full-canvas layers pass html or a page object_id at create with uniquely named "
            "top-level data-layer siblings. Then layer_add {type: "
            "text | image | shape | html, x, y (centre 0..1), w, h, scale, rotation, opacity, blend (normal, "
            "multiply, screen, overlay, lighten, darken, add, difference, soft-light, hard-light, color-dodge), "
            "effects {blur, brightness, contrast, saturate, hue, grayscale, sepia, invert, shadow, glow}, mask "
            "{shape: circle | rounded | fade-bottom | fade-top | fade-left | fade-right, radius}, crop [l, t, r, b], "
            "name; text: text, sub, kicker, style {size, weight, color, align, font, bg, radius, pad}; image: src "
            "(media: or a file), fit, radius; shape: shape rect | circle | line | arrow | underline, fill, stroke, "
            "stroke_w; html: any HTML/CSS fragment}, layer_update (layer: id or name + fields), layer_remove, "
            "layer_move (to = z-order, 0 bottom), layer_duplicate, settings (size, bg). layers=[...] = many in one "
            "call. Each edit is a version the user can undo."),
            parameters={"op": {"type": "string", "description": "The edit"},
                        "object_id": {"type": "string", "description": "Design, source HTML page for create, or JS plate for from_code", **o},
                        "base_version": {"type": "integer", "description": "Design revision before an edit or rebuild. Reopen if stale. Stop on a branch.", **o},
                        "time": {"type": "number", "description": "from_code or rebuild frame in seconds", **o},
                        "title": {"type": "string", "description": "create: the title", **o},
                        "size": {"description": "create/settings: a size name or [w, h]", **o},
                        "bg": {"description": "Background color or {gradient, angle, radial}", **o},
                        "layer": {"type": "string", "description": "layer id or name", **o},
                        "layers": {"type": "array", "items": {"type": "object"}, "description": "Many layer edits in one call", **o},
                        "type": {"type": "string", "description": "text, image, shape or html", **o},
                        "x": {"type": "number", "description": "centre x 0..1", **o}, "y": {"type": "number", "description": "centre y 0..1", **o},
                        "w": {"type": "number", "description": "width 0..1", **o}, "h": {"type": "number", "description": "height 0..1", **o},
                        "scale": {"type": "number", "description": "scale", **o}, "rotation": {"type": "number", "description": "degrees", **o},
                        "opacity": {"type": "number", "description": "0..1", **o},
                        "blend": {"type": "string", "description": "blend mode", **o},
                        "effects": {"type": "object", "description": "filters", **o},
                        "mask": {"type": "object", "description": "{shape, radius}", **o},
                        "crop": {"type": "array", "items": {"type": "number"}, "description": "[l, t, r, b] 0..1", **o},
                        "text": {"type": "string", "description": "text layer words", **o},
                        "sub": {"type": "string", "description": "second line", **o},
                        "kicker": {"type": "string", "description": "small label", **o},
                        "style": {"type": "object", "description": "text style", **o},
                        "src": {"type": "string", "description": "image layer: media:, a file, or obj:<id>@v<n>#<layer> (stays linked; @v and #layer optional)", **o},
                        "shape": {"type": "string", "description": "shape kind", **o},
                        "fill": {"type": "string", "description": "shape color, e.g. #0b3d2e", **o},
                        "stroke": {"type": "string", "description": "shape outline color", **o},
                        "stroke_w": {"type": "number", "description": "outline px", **o},
                        "radius": {"type": "number", "description": "corner px", **o},
                        "fit": {"type": "string", "description": "image: cover or contain", **o},
                        "hidden": {"type": "boolean", "description": "hide the layer", **o},
                        "html": {"type": "string", "description": "html layer fragment", **o},
                        "name": {"type": "string", "description": "a name for the layer", **o},
                        "to": {"type": "integer", "description": "layer_move: z position", **o}},
            required=["op"], **ro),
        ToolSpec(name="image_export", description=(
            "Draw a design or layered SVG painting plate to a picture (png, jpg or webp; scale 0.25-4) in the user's "
            "Pictures/IRIS folder and as a picture plate on the board. Returns image_path - look at it before "
            "you call the design done. PNG exports compare pixels against the previous render of the same use. "
            "Check changed bounds against intent and inspect protected areas."),
            parameters={"object_id": {"type": "string", "description": "The design plate"},
                        "layer": {"type": "string", "description": "Export just this named layer on transparency (use PNG)", **o},
                        "overlap": {"type": "array", "items": {"type": "string"}, "description": "Full design PNG only. Two visible layer names or IDs to measure shared pixels, bounds and front layer.", **o},
                        "format": {"type": "string", "enum": ["png", "jpg", "webp"], "description": "File type", **o},
                        "scale": {"type": "number", "description": "Pixel scale (default 1)", **o},
                        "name": {"type": "string", "description": "File name", **o},
                        "save_as": {"type": "string", "description": "Also save at this project path", **o}},
            required=["object_id"], long_running=True, **ro),
        ToolSpec(name="page_edit", description=(
            "Edit a web page plate (kind page; make one with board_add kind=page) by its DOM, never by string "
            "search: edits=[{op, selector, index?, ...}] - set_text {text}, set_html {html}, set_attr {attrs}, "
            "remove_attr {names}, set_style {style: {prop: value}}, add_class / remove_class {class}, insert "
            "{html, position: append | prepend | before | after}, replace {html}, remove, add_css {css} (a style "
            "rule block, no selector), set_title {text}. index picks one of several matches. All edits apply, "
            "then ONE version is saved; the first failing edit saves nothing."),
            parameters={"object_id": {"type": "string", "description": "The page plate"},
                        "edits": {"type": "array", "minItems": 1, "items": {
                            "type": "object", "required": ["op"], "properties": {
                                "op": {"type": "string"},
                                "selector": {"type": "string"},
                                "index": {"type": "integer"},
                                "html": {"type": "string", "description": "Required for set_html, insert and replace"},
                                "text": {"type": "string", "description": "Required for set_text and set_title"},
                            }}, "description": "[{op, selector, ...}]"},
                        "base_version": {"type": "integer", "description": "The version you read", **o}},
            required=["object_id", "edits"], **ro),
        ToolSpec(name="page_check", description=(
            "Open a web page plate at phone, tablet and desktop sizes in a sandbox: a screenshot of each "
            "(image_path), script errors, horizontal overflow, and accessibility issues (images without alt, "
            "empty links/buttons, heading jumps, no lang/title). Look at the pictures before you call it done."),
            parameters={"object_id": {"type": "string", "description": "The page plate"},
                        "click": {"type": "string", "description": "Click this unique CSS selector in each fresh viewport", **o},
                        "observe": {"type": "string", "description": "One CSS selector for visible text, on initial display or after click", **o},
                        "expected_text": {"type": "string", "description": "Use observe for static text (views[].observation). Optional exact expected_text. For behavior, click requires observe and expected_text plus a visible change. Check interaction.passed and problems.", **o},
                        "sizes": {"type": "array", "items": {"type": "string"}, "description": "phone, tablet, desktop", **o},
                        "capture": {"type": "boolean", "description": "Keep each screenshot as a pinned output_ref for other plates", **o},
                        "full_page": {"type": "boolean", "description": "Whole page (default true) or the first screen", **o}},
            required=["object_id"], long_running=True, **ro),
        ToolSpec(name="video_inspect", description=(
            "Check a clip or an exported video: duration, streams, loudness, black spans and frame pictures. "
            "Audio-only media returns integrated loudness_lufs, duration and channels. Compare to the brief. "
            "For video, frames picks up to 10 stills alongside the contact sheet."),
            parameters={"media": {"type": "string", "description": "A media: name", **o},
                        "object_id": {"type": "string", "description": "An exported video plate", **o},
                        "frames": {"description": "Times for frame pictures, or a count (e.g. 12 for twelve even stills)", **o}},
            parallel_safe=True, **ro),
    ]
    # every media maker can save its file where the plan wants it (A8, 2026-12-07)
    for sp in specs:
        if sp.name in _SAVE_AS_TOOLS:
            sp.parameters["save_as"] = {"type": "string", "optional": True, "description":
                                        "Also save the file at this path in the project, e.g. assets/stills/01.png"}
    return specs


def get_registry_tools(also_allow=frozenset()) -> List[Dict[str, Any]]:
    """LLM-facing tool descriptors for function calling.

    Drop-in replacement for ``AgentToolBridge.get_available_tools``:
      * capability gate (internet / desktop) via ``capability_allowed``
      * developer-only tool filtering via CapabilitySet (personal mode)
    Mirrors the shape get_available_tools() returns so the LLM sees identical
    tool schemas.
    """
    out: List[Dict[str, Any]] = []
    for spec in _REGISTRY.values():
        if getattr(spec, "hidden", False):
            continue  # Session-326: internal recovery node, never LLM-facing
        if not capability_allowed(spec):
            continue
        # [13.3] Runtime capability gate — developer-only tools blocked in personal mode
        try:
            from backend.capabilities import CapabilitySet
            # also_allow: a Personal-mode turn in a connected user project gets
            # its project tools (workspace hub REQ-14; runtime gate re-checks).
            if not CapabilitySet.is_tool_allowed(spec.name) and spec.name not in also_allow:
                continue
        except Exception:
            pass  # if CapabilitySet is unavailable, expose the tool
        tool = {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.parameters,
            "category": spec.category,
        }
        if spec.mcp_server:
            tool["server"] = spec.mcp_server
        out.append(tool)
    return out


# ── Builtin tool registration ─────────────────────────────────────────────────
def register_builtin_tools() -> None:
    """Register every core backend tool as a ToolSpec.

    Pure data only — no heavy imports.  Safe to call at module import.
    Metadata is transcribed from AgentToolBridge.get_available_tools() and the
    execute_tool() dispatch map in tool_bridge.py so the registry is the single
    source of truth.
    """
    specs: List[ToolSpec] = []

    # ── Vision (routed to the vision MCP server) ─────────────────────────────
    # THESE TOOLS LOOK AT THE USER'S LIVE SCREEN. Their descriptions must say so
    # and must carry the same anti-misuse guardrail `take_screenshot` already
    # has, because the model picks tools by reading them.
    #
    # Observed live 2026-08-17 (conv-23): DER step 4 was "Extract dev script and
    # RAM amount from COLLECTED DATA" — pure synthesis over steps 1-3 — and the
    # Tool-role model chose `vision_get_context`, whose entire description was
    # "Get current screen context from VisionSystem". Reading that list, "get
    # current screen CONTEXT" looks like "retrieve the context I collected". It
    # then blocked 4m41s cold-loading the vision server and returned a
    # description of an unrelated YouTube page that fed into the final answer.
    #
    # Vision is NOT browser-only (it reads the desktop too), so the fix is not
    # to gate it on web mode — it is to make the descriptions unambiguous about
    # what they see and when NOT to reach for them.
    _VISION_GUARD = (
        " ONLY use when the task requires SEEING what is on the user's screen "
        "right now. Do NOT use it to retrieve, recall or summarise data that "
        "earlier steps already collected — that data is in the step results, "
        "not on the screen."
    )
    specs += [
        ToolSpec(
            name="vision_detect_element",
            description=(
                "Locate a GUI element on the user's LIVE SCREEN by description."
                + _VISION_GUARD
            ),
            parameters={"description": {"type": "string", "description": "Element to find"}},
            category="vision", executor="mcp", mcp_server="vision",
            mcp_tool="vision.find_ui_element", parallel_safe=True,
        ),
        ToolSpec(
            name="vision_analyze_screen",
            description=(
                "Capture the user's LIVE SCREEN and describe what is visible on it."
                + _VISION_GUARD
            ),
            parameters={}, category="vision", executor="mcp", mcp_server="vision",
            mcp_tool="vision.analyze_screen", parallel_safe=True,
        ),
        ToolSpec(
            name="vision_validate_action",
            description=(
                "Check whether a GUI action can be performed on an element "
                "currently visible on the user's LIVE SCREEN." + _VISION_GUARD
            ),
            parameters={
                "action": {"type": "string", "description": "Action (click, type, etc.)"},
                "target": {"type": "string", "description": "Element description"},
            },
            category="vision", executor="mcp", mcp_server="vision",
            mcp_tool="vision.suggest_next_action", parallel_safe=True,
        ),
        ToolSpec(
            name="vision_get_context",
            description=(
                "Describe what is on the user's LIVE SCREEN at this moment "
                "(captures a frame from the display)." + _VISION_GUARD
            ),
            parameters={}, category="vision", executor="mcp", mcp_server="vision",
            mcp_tool="vision.describe_live_frame", parallel_safe=True,
        ),
    ]

    # ── Screen (desktop-control, routed to the GUI operator) ─────────────────
    specs += [
        ToolSpec(
            name="take_screenshot",
            description=(
                "Capture a screenshot of the user's screen so IRIS can SEE what is "
                "on the desktop. ONLY use when the user explicitly wants IRIS to look "
                "at or interact with the screen (e.g. 'look at my screen', 'what's on "
                "my desktop', 'click that button'). For FINDING INFORMATION or ANSWERING "
                "QUESTIONS, use the 'web_search' tool (exa) instead — do NOT screenshot "
                "to research a topic."
            ),
            parameters={}, category="vision", executor="gui",
            requires_desktop=True, parallel_safe=False,
        ),
        ToolSpec(
            name="screenshot_page",
            description=(
                "Take a picture of a WEB PAGE and show it in the chat. Use when "
                "the user wants to SEE a page ('show me that page', 'what does "
                "it look like', 'screenshot that site'). With no URL it "
                "photographs the page open in the live browser, exactly as the "
                "agent left it (signed in, clicked through, scrolled). "
                "This is for SHOWING a page, not for reading one — to get a "
                "page's TEXT or to answer a question from it, use 'web_search' "
                "or the crawler instead, which are far cheaper. For the user's "
                "own DESKTOP rather than a web page, use 'take_screenshot'."
            ),
            parameters={
                "url": {
                    "type": "string",
                    "description": "Full http(s) URL of the page to photograph; "
                                   "leave out for the page open in the live browser",
                    "optional": True,
                },
            },
            category="vision", executor="internal",
            requires_internet=True, parallel_safe=False,
        ),
        ToolSpec(
            name="start_screen_monitor",
            description="Start background screen monitoring for proactive help",
            parameters={"interval": {"type": "integer", "description": "Check interval in seconds"}},
            category="vision", executor="gui", requires_desktop=True, parallel_safe=False,
        ),
    ]

    # ── WEB / GUI control (desktop-control) ──────────────────────────────────
    specs += [
        ToolSpec(
            name="gui_click",
            description="Click at coordinates or on an element",
            parameters={"x": {"type": "integer"}, "y": {"type": "integer"}},
            category="web", executor="gui", requires_desktop=True, parallel_safe=False,
        ),
        ToolSpec(
            name="gui_type",
            description="Type text at current position or coordinates",
            parameters={
                "text": {"type": "string"},
                "x": {"type": "integer", "optional": True},
                "y": {"type": "integer", "optional": True},
            },
            category="web", executor="gui", requires_desktop=True, parallel_safe=False,
        ),
        ToolSpec(
            name="gui_press_key",
            description="Press a keyboard key",
            parameters={"key": {"type": "string", "description": "Key name (ctrl, enter, etc.)"}},
            category="web", executor="gui", requires_desktop=True, parallel_safe=False,
        ),
    ]

    # ── MCP tools (browser / file / system / app / github / gui_automation) ──
    specs += [
        ToolSpec(
            name="create_skill",
            description="Create a new learned skill",
            parameters={"name": {"type": "string"}, "content": {"type": "string"}},
            category="system", executor="mcp", mcp_server="internal", mcp_tool="create_skill",
        ),
        ToolSpec(
            name="open_url",
            description="Open URL in the in-app browser surface",
            parameters={"url": {"type": "string"}},
            category="web", executor="mcp", mcp_server="browser", mcp_tool="open_url",
            # REQ-16 AC3 (T29): open_url is gated like every other network tool —
            # requires internet access. requires_desktop stays True (the tool is
            # still listed under desktop-control tools); the gate reports the
            # ACTUAL denying capability via capability_denied_by().
            requires_internet=True,
            requires_desktop=True,
        ),
        ToolSpec(
            name="read_file",
            description="Read a file (optionally only start_line..end_line)",
            parameters={
                "path": {"type": "string"},
                "start_line": {"type": "integer", "description": "First line (1-based)", "optional": True},
                "end_line": {"type": "integer", "description": "Last line (inclusive)", "optional": True},
            },
            category="file", executor="mcp", mcp_server="file_manager", mcp_tool="read_file",
            permission_tier="read_only", parallel_safe=True, critical=True,
        ),
        # authored_by="brain" (owner decision 2026-09-29, split roles): the
        # small tool model picks the tool and path; the Brain writes these
        # fields (backend/agent/brain_author.py). Not part of the JSON schema.
        ToolSpec(
            name="edit_file",
            description="Fix or change code in an existing file: replace exact old text with new text",
            parameters={
                "path": {"type": "string"},
                "old": {"type": "string", "description": "Exact current text, must match once", "authored_by": "brain"},
                "new": {"type": "string", "description": "Replacement text", "authored_by": "brain"},
            },
            category="file", executor="mcp", mcp_server="file_manager", mcp_tool="edit_file",
            permission_tier="side_effect",
        ),
        ToolSpec(
            name="write_file",
            description="Create a new file or replace a whole file",
            parameters={"path": {"type": "string"}, "content": {"type": "string", "authored_by": "brain"}},
            category="file", executor="mcp", mcp_server="file_manager", mcp_tool="write_file",
            permission_tier="side_effect",
        ),
        ToolSpec(
            name="list_directory",
            description="List directory",
            parameters={"path": {"type": "string"}},
            category="file", executor="mcp", mcp_server="file_manager", mcp_tool="list_directory",
            permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="create_directory",
            description="Create directory",
            parameters={"path": {"type": "string"}},
            category="file", executor="mcp", mcp_server="file_manager", mcp_tool="create_directory",
            permission_tier="side_effect",
        ),
        ToolSpec(
            name="delete_file",
            description="Delete file/directory",
            parameters={"path": {"type": "string"}},
            category="file", executor="mcp", mcp_server="file_manager", mcp_tool="delete_file",
            permission_tier="destructive",
        ),
        ToolSpec(
            # REQ-18 (T0h): fast codebase search over the bundled ripgrep.
            name="grep_files",
            description=(
                "Fast content search with ripgrep: regex pattern across a directory "
                "tree, .gitignore respected by default. Returns matching PATHS by "
                "default; use output_mode='content' for lines or 'count' for per-file counts."
            ),
            parameters={
                "pattern": {"type": "string", "description": "Regex pattern to search for"},
                "path": {"type": "string", "description": "Directory scope (defaults to the session workdir)", "optional": True},
                "glob": {"type": "string", "description": "Glob filter, e.g. '*.py'", "optional": True},
                "output_mode": {"type": "string", "description": "files_with_matches (default) | content | count", "optional": True},
                "context_lines": {"type": "integer", "description": "Context lines around content matches", "optional": True},
                "max_results": {"type": "integer", "description": "Result cap (default 100); truncation is reported", "optional": True},
                "no_ignore": {"type": "boolean", "description": "Search ignored files too (.gitignore opt-out)", "optional": True},
            },
            category="file", executor="dev", permission_tier="read_only",
            parallel_safe=True, developer_only=True,
            critical=True,
        ),
        ToolSpec(
            name="glob_files",
            description=(
                "Fast filename search with ripgrep --files: glob pattern like '**/*.tsx', "
                ".gitignore respected by default, results most-recently-modified first."
            ),
            parameters={
                "pattern": {"type": "string", "description": "Glob pattern, e.g. '**/*.tsx'"},
                "path": {"type": "string", "description": "Directory scope (defaults to the session workdir)", "optional": True},
                "max_results": {"type": "integer", "description": "Result cap (default 200); truncation is reported", "optional": True},
                "no_ignore": {"type": "boolean", "description": "Search ignored files too (.gitignore opt-out)", "optional": True},
            },
            category="file", executor="dev", permission_tier="read_only",
            parallel_safe=True, developer_only=True,
        ),
        ToolSpec(
            name="get_system_info",
            description="Get system information",
            parameters={}, category="system", executor="mcp", mcp_server="system",
            mcp_tool="get_system_info", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="lock_screen",
            description="Lock the screen",
            parameters={}, category="system", executor="mcp", mcp_server="system",
            mcp_tool="lock", requires_desktop=True, permission_tier="destructive", parallel_safe=False,
        ),
        ToolSpec(
            name="shutdown",
            description="Shutdown system",
            parameters={"delay": {"type": "integer", "optional": True}},
            category="system", executor="mcp", mcp_server="system", mcp_tool="shutdown",
            requires_desktop=True, permission_tier="destructive", parallel_safe=False,
        ),
        ToolSpec(
            name="restart",
            description="Restart system",
            parameters={"delay": {"type": "integer", "optional": True}},
            category="system", executor="mcp", mcp_server="system", mcp_tool="restart",
            requires_desktop=True, permission_tier="destructive", parallel_safe=False,
        ),
        ToolSpec(
            name="launch_app",
            description="Launch an application",
            parameters={"app_name": {"type": "string"}},
            category="app", executor="mcp", mcp_server="app_launcher", mcp_tool="launch_app",
            requires_desktop=True, parallel_safe=False,
        ),
        ToolSpec(
            name="open_file",
            description="Open file with default app",
            parameters={"file_path": {"type": "string"}},
            category="app", executor="mcp", mcp_server="app_launcher", mcp_tool="open_file",
            requires_desktop=True, parallel_safe=False,
        ),
        # GitHub (PAT-based)
        ToolSpec(
            name="github_get_user",
            description="Get authenticated GitHub user info",
            parameters={}, category="github", executor="mcp", mcp_server="github",
            mcp_tool="github_get_user", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="github_list_repos",
            description="List user's GitHub repositories",
            parameters={}, category="github", executor="mcp", mcp_server="github",
            mcp_tool="github_list_repos", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="github_get_repo_branches",
            description="List branches for a GitHub repo",
            parameters={"repo_full_name": {"type": "string"}},
            category="github", executor="mcp", mcp_server="github",
            mcp_tool="github_get_repo_branches", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="github_generate_ssh_key",
            description="Generate SSH key for GitHub",
            parameters={"name": {"type": "string"}, "key_type": {"type": "string"}},
            category="github", executor="mcp", mcp_server="github",
            mcp_tool="github_generate_ssh_key", permission_tier="side_effect", parallel_safe=False,
        ),
        ToolSpec(
            name="github_list_ssh_keys",
            description="List generated SSH keys",
            parameters={}, category="github", executor="mcp", mcp_server="github",
            mcp_tool="github_list_ssh_keys", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="github_delete_ssh_key",
            description="Delete a generated SSH key",
            parameters={"name": {"type": "string"}},
            category="github", executor="mcp", mcp_server="github",
            mcp_tool="github_delete_ssh_key", permission_tier="destructive", parallel_safe=False,
        ),
        ToolSpec(
            name="github_connect_pat",
            description="Connect to GitHub with a PAT",
            parameters={"token": {"type": "string"}},
            category="github", executor="mcp", mcp_server="github",
            mcp_tool="github_connect_pat", permission_tier="side_effect", parallel_safe=False,
        ),
        # GUI Automation
        ToolSpec(
            name="gui_automate_click",
            description="Automated GUI click",
            parameters={"x": {"type": "integer"}, "y": {"type": "integer"}},
            category="gui", executor="mcp", mcp_server="gui_automation", mcp_tool="click",
            requires_desktop=True, parallel_safe=False,
        ),
        ToolSpec(
            name="gui_automate_type",
            description="Automated GUI typing",
            parameters={"text": {"type": "string"}},
            category="gui", executor="mcp", mcp_server="gui_automation", mcp_tool="type",
            requires_desktop=True, parallel_safe=False,
        ),
    ]

    # ── Git + Shell (developer mode, executed via subprocess) ────────────────
    specs += [
        ToolSpec(
            name="git_status",
            description="Show working tree status (staged, unstaged, untracked files)",
            parameters={"repo_path": {"type": "string", "description": "Absolute path to the git repo (optional, defaults to IRISVOICE root)"}},
            category="git", executor="dev", permission_tier="read_only", parallel_safe=True, critical=True,
        ),
        ToolSpec(
            name="git_diff",
            description="Show diff of staged or unstaged changes",
            parameters={
                "repo_path": {"type": "string"},
                "staged": {"type": "boolean", "description": "If true, show staged diff; otherwise unstaged"},
            },
            category="git", executor="dev", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="git_log",
            description="Show recent commit history",
            parameters={
                "repo_path": {"type": "string"},
                "n": {"type": "integer", "description": "Number of commits to show (default 10)", "optional": True},
            },
            category="git", executor="dev", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="git_commit",
            description="Stage all changed files and create a commit",
            parameters={
                "message": {"type": "string", "description": "Commit message"},
                "repo_path": {"type": "string"},
            },
            category="git", executor="dev", permission_tier="side_effect", parallel_safe=False,
        ),
        ToolSpec(
            name="git_create_branch",
            description="Create and switch to a new branch",
            parameters={
                "branch": {"type": "string", "description": "New branch name"},
                "repo_path": {"type": "string"},
            },
            category="git", executor="dev", permission_tier="side_effect", parallel_safe=False,
        ),
        ToolSpec(
            name="git_checkout",
            description="Switch to an existing branch",
            parameters={"branch": {"type": "string"}, "repo_path": {"type": "string"}},
            category="git", executor="dev", permission_tier="side_effect", parallel_safe=False,
        ),
        ToolSpec(
            name="git_push",
            description="Push current branch to origin",
            parameters={
                "repo_path": {"type": "string"},
                "force": {"type": "boolean", "description": "Force push (default false)", "optional": True},
            },
            category="git", executor="dev", permission_tier="side_effect", parallel_safe=False,
        ),
        ToolSpec(
            name="run_command",
            description=(
                "Run a shell command in the project directory (npm, python, pytest, etc.). "
                "Returns the exit code and the output; a non-zero exit code means the command failed."
            ),
            parameters={
                "command": {"type": "string", "description": "Command to run"},
                "cwd": {"type": "string", "description": "Leave it out: the command runs in the project folder. Only for a subfolder of the project, as a relative path", "optional": True},
                "timeout": {"type": "integer", "description": "Seconds to allow, default 300, max 600. Raise it for long test suites or builds.", "optional": True},
            },
            category="shell", executor="dev", permission_tier="side_effect", parallel_safe=False,
        ),
        ToolSpec(
            name="run_python",
            description=(
                "Run Python in this conversation's persistent namespace: variables stay between calls. "
                "Values you name by wb: reference can be read again later. "
                "Large values stay in variables: print slices of them, not the whole value. "
                "fresh=true: save the values you named by wb: reference, start a new empty namespace, then run. "
                "close=true: run, save the values you named by wb: reference, then end the workbench."
            ),
            parameters={
                "code": {"type": "string", "description": "Python code; the value of a final expression is returned"},
                "purpose": {"type": "string", "description": "One line: why this code runs"},
                "timeout_s": {"type": "integer", "description": "Seconds to allow, default 60, max 300", "optional": True},
                "fresh": {"type": "boolean", "description": "True: save named values, start a new empty namespace, then run", "optional": True},
                "close": {"type": "boolean", "description": "True: run, save named values, then end the workbench", "optional": True},
            },
            category="shell", executor="dev", permission_tier="side_effect", parallel_safe=False,
        ),
    ]

    # ── Memory / Research / Internal ─────────────────────────────────────────
    specs += [
        ToolSpec(
            name="read_shell_output",
            description=(
                "Return the EXACT output of an earlier shell command by its ref "
                "(e.g. 's3'), as listed in the '[earlier shell output is retained]' "
                "index. Use this whenever a question refers to what a previous "
                "command printed. Never answer from memory of the output -- read it."
            ),
            parameters={"ref": {
                "type": "string",
                "description": "Record ref from the retained-output index, e.g. 's3'",
            }},
            category="shell", executor="internal", permission_tier="read_only",
            parallel_safe=True, critical=False,
        ),
        # ── custom MCP servers (owner, 2026-12-01; backend/mcp/custom_servers.run_agent_tool) ──────────────────
        ToolSpec(
            name="mcp_list_servers",
            description=("List the connected outside services: the integrations the user turned on (Gmail, "
                         "Telegram, Discord, email) and the custom MCP servers - whether each is connected and the "
                         "tools it offers (name - what it does). Call this before mcp_call."),
            parameters={},
            category="system", executor="internal", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="mcp_call",
            description=("Call one tool of a connected service (an integration such as gmail or discord, or a "
                         "custom MCP server). `server` and `tool` come from mcp_list_servers; `arguments` is the "
                         "tool's input object. Returns the tool's result."),
            parameters={
                "server": {"type": "string", "description": "The server name, from mcp_list_servers"},
                "tool": {"type": "string", "description": "The tool name on that server"},
                "arguments": {"type": "object", "optional": True, "description": "The tool's input (an object)"},
            },
            required=["server", "tool"],
            category="system", executor="internal", permission_tier="side_effect",
        ),
        ToolSpec(
            name="mcp_add_server",
            description=("Set up a NEW MCP server and connect it - run mcp_search first (refused otherwise) and use a "
                         "result's `add_with`, or the `add_with` of mcp_scaffold_server. stdio: `command` (npx, node, python or a path) "
                         "and `args` (for a server you wrote: command python, args the path of its .py file); "
                         "websocket/http: `url`. `env`: plain settings only - the user adds secrets (API keys) in "
                         "Automate > Integrations. The user always approves this first: it starts a program."),
            parameters={
                "name": {"type": "string", "description": "Short name: lowercase letters, digits, - or _"},
                "type": {"type": "string", "optional": True, "description": "stdio (default), websocket or http"},
                "command": {"type": "string", "optional": True, "description": "stdio: the program to start"},
                "args": {"type": "array", "optional": True, "description": "stdio: the program's arguments"},
                "url": {"type": "string", "optional": True, "description": "websocket/http: the server address"},
                "env": {"type": "object", "optional": True, "description": "Plain KEY=value settings (no secrets)"},
            },
            required=["name"],
            category="system", executor="internal", permission_tier="destructive",
        ),
        ToolSpec(
            name="mcp_search",
            description=("Search the official MCP registry for a server that connects IRIS to an app or service "
                         "(Blender, a game, a website, a tool). Each result has what it does, its source, and "
                         "`add_with` - the ready setup for mcp_add_server - plus the settings and secrets it needs. "
                         "Always search before mcp_add_server or mcp_scaffold_server (they refuse otherwise). "
                         "ONLY for a service that is NOT connected yet: it returns no data from a connected one - "
                         "for Gmail, Discord, Telegram or any server in mcp_list_servers use mcp_call."),
            parameters={"query": {"type": "string", "description": "The app or service name, e.g. blender"}},
            required=["query"],
            category="system", executor="internal", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="mcp_scaffold_server",
            description=("Build a NEW MCP server when mcp_search found none that fits: writes a working Python server "
                         "(standard library only) with one empty function per tool. Then fill in each tool_<name> "
                         "function with edit_file and add it with mcp_add_server (`add_with` in the answer). "
                         "`tools`: [{name, description, parameters: {arg: {type, description}}, required: [arg]}]."),
            parameters={
                "name": {"type": "string", "description": "Short name: lowercase letters, digits, - or _"},
                "description": {"type": "string", "description": "What the server connects IRIS to"},
                "tools": {"type": "array", "description": "The tools: [{name, description, parameters, required}]"},
                "overwrite": {"type": "boolean", "optional": True, "description": "Replace an existing server file"},
            },
            required=["name", "tools"],
            category="system", executor="internal", permission_tier="side_effect",
        ),
        ToolSpec(
            name="recall_memory",
            description=(
                "Search long-term episodic memory for relevant past context, "
                "solutions, or patterns. Use when you need prior knowledge for the current sub-task. "
                "Returns chunks (episodic text), chain (earlier turns and taught facts), "
                "episodes (prior similar tasks), and pins (explicit notes the user or "
                "you saved to memory)."
            ),
            parameters={
                "query": {"type": "string", "description": "What to search for"},
                "since": {"type": "string", "optional": True, "description": (
                    "Optional lower time bound: ISO date/time or epoch seconds.")},
                "until": {"type": "string", "optional": True, "description": (
                    "Optional upper time bound: ISO date/time or epoch seconds.")},
                "tool_name": {"type": "string", "optional": True, "description": (
                    "Optional: only chunks produced by this tool.")},
            },
            category="memory", executor="memory", permission_tier="read_only",
            parallel_safe=True, critical=True,
        ),
        ToolSpec(
            name="remember",
            description=(
                "Store a durable fact the user stated (attribute + value) so "
                "recall_memory can return it later. Use for explicit 'remember "
                "this' facts, preferences, names, and codes. Do not use for "
                "reminders or tasks."
            ),
            parameters={
                "attribute": {"type": "string", "description": (
                    "What the fact is about, e.g. 'library card number'.")},
                "value": {"type": "string", "description": (
                    "The exact value to store, e.g. '880417'.")},
            },
            category="memory", executor="memory", permission_tier="side_effect",
            parallel_safe=False, critical=False,
        ),
        ToolSpec(
            name="forget",
            description=(
                "Delete a durable fact the user asked you to forget, so "
                "recall_memory stops returning it. Use the same attribute you "
                "stored with `remember` (e.g. 'library card number'). Pass "
                "value only to confirm the current value."
            ),
            parameters={
                "attribute": {"type": "string", "description": (
                    "What the fact is about, e.g. 'library card number'.")},
                "value": {"type": "string", "description": (
                    "Optional: the current value, to avoid deleting a fact the "
                    "user has since changed.")},
            },
            category="memory", executor="memory", permission_tier="side_effect",
            parallel_safe=False, critical=False,
        ),
        ToolSpec(
            name="improve_self",
            description=(
                "SELF-IMPROVEMENT ONLY — does NOT browse the web or fetch external information. "
                "Improves the agent's own skills, behaviours, explanations, processes, or response "
                "styles using locally stored benchmark prompts (AutoResearch loop). "
                "Use action='run_now' with topic+content to improve a specific piece of text/concept, "
                "action='start' for the background timer loop, action='stop' to halt it, or "
                "action='status' for recent results. "
                "For fetching real-world data, web pages, or researching a company/topic from the internet, "
                "use 'crawler_query' instead — this tool cannot access the web."
            ),
            parameters={
                "action": {"type": "string", "enum": ["run_now", "start", "stop", "status"], "description": "What to do"},
                "topic": {"type": "string", "description": "What to improve — a short label like 'Python debugging' or 'response formatting'. Used with run_now."},
                "content": {"type": "string", "description": "The current version of the text/concept to improve. If omitted, picks the lowest-confidence item from memory. Used with run_now."},
                "test_prompts": {"type": "array", "items": {"type": "string"}, "description": "Optional: custom test prompts to benchmark variants against (only used with run_now)", "optional": True},
                "interval": {"type": "number", "description": "Optional: loop interval in seconds when using action=start (default 1800)", "optional": True},
            },
            category="research", executor="research", permission_tier="side_effect", parallel_safe=False,
        ),
        ToolSpec(
            name="ask_user_question",
            description="Ask the user a question mid-task. Requires user input. "
                        "Pass non_blocking=true (with parked_url + run_id) to raise the "
                        "question card and return immediately so the task keeps going; "
                        "the parked source is resumed when the answer arrives.",
            parameters={
                "text": {"type": "string", "description": "The question to ask"},
                "options": {"type": "array", "items": {"type": "string"}, "description": "Optional: multiple-choice options", "optional": True},
                "allow_other": {"type": "boolean", "description": "Allow free-form input (default: true)", "optional": True},
                "non_blocking": {"type": "boolean", "description": "If true, raise the card and return immediately (REQ-13 AC1)", "optional": True},
                "parked_url": {"type": "string", "description": "Source URL to park behind the question (REQ-13 AC2)", "optional": True},
                "run_id": {"type": "string", "description": "Research run id for the parked-source registry (REQ-13 AC6)", "optional": True},
                "wall_kind": {"type": "string", "enum": ["captcha", "login", "paywall", "unknown"], "description": "Wall that blocked the source (REQ-13)", "optional": True},
            },
            # Item-4 (2026-09-24): the handler requires `text` — see
            # _handle_ask_user_question. Declaring it here refuses an args-less
            # call BEFORE dispatch (live: two turns named this tool with no
            # arguments, and the failure cost a round trip plus a graft chain).
            required=["text"],
            category="system", executor="internal", permission_tier="read_only", parallel_safe=False,
        ),
        ToolSpec(
            name="speak",
            description=(
                "Speak text aloud via TTS. You may proactively call this at ANY time and for ANY "
                "reason — to raise a concern, flag a risk, give feedback, ask for attention, or share "
                "a status update — not only at the end of a task. Use it whenever the user should HEAR "
                "something without reading. Fire-and-forget: returns immediately and never blocks. "
                "Text is capped at 500 chars. The same spoken words are also delivered to any connected "
                "external channels (e.g. Telegram) so the user hears you there too."
            ),
            parameters={
                "text": {"type": "string", "description": "The text to speak (max 500 characters)"},
                "priority": {"type": "string", "enum": ["normal", "high", "low"], "description": "Speech priority (default: normal)", "optional": True},
                "interrupt": {"type": "boolean", "description": "If true and priority is high, interrupt current TTS to speak immediately (default: false)", "optional": True},
            },
            category="system", executor="internal", permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="get_rendered_documents",
            description=(
                "Return the active conversation's rendered document DATA (content, "
                "variants, sources, source_document_id, har_path) so you can recombine "
                "or re-render prior documents. Use this when the user asks to 'combine', "
                "'merge', or 'reuse' earlier documents, or when you need a document's "
                "provenance/HAR to decide if a source is stale. Returns FULL data (not "
                "the light UI metadata). Cross-thread capable: if ``conversation_id`` is "
                "provided it returns THAT thread's documents (use ``list_conversations`` "
                "to discover prior threads); otherwise the active conversation's."
            ),
            parameters={
                "conversation_id": {
                    "type": "string",
                    "description": "Optional: conversation to read (defaults to the active conversation). Pass a different thread's id to reuse its existing rendered data.",
                },
            },
            category="memory", executor="internal", requires_internet=False,
            permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="list_conversations",
            description=(
                "List every conversation thread that has at least one rendered "
                "document, newest-first (returns conversation_id, doc_count, "
                "latest_created_at). Use this to DISCOVER prior threads — e.g. when "
                "the user says 'continue the previous task' or 'use the document from "
                "before' — then call get_rendered_documents(conversation_id=...) on the "
                "relevant thread to pull its EXISTING data instead of re-searching the "
                "web. Cross-thread discovery; read-only."
            ),
            parameters={},
            category="memory", executor="internal", requires_internet=False,
            permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="recall_research",
            description=(
                "Read EARLIER web research the system already kept (any conversation): "
                "each record has the date, the query, a summary, and claims with their "
                "source URLs. Pass ``query`` to find records close in meaning, or "
                "``document_id`` (from a PRIOR RESEARCH section or an earlier call) to "
                "read one. Use it to answer from or compare with what was found before "
                "without searching again. Read-only; it stores nothing."
            ),
            parameters={
                "query": {
                    "type": "string",
                    "description": "What the earlier research was about (matched by meaning).",
                    "optional": True,
                },
                "document_id": {
                    "type": "string",
                    "description": "Exact id of one research record.",
                    "optional": True,
                },
            },
            category="memory", executor="internal", requires_internet=False,
            permission_tier="read_only", parallel_safe=True,
        ),
        ToolSpec(
            name="combine_documents",
            description=(
                "Combine several rendered documents into ONE new render (the "
                "'combine A + B' path). Content is concatenated and the SOURCE "
                "list is the union of all inputs, so provenance is preserved on "
                "the combined doc. Use this when the user asks to 'merge', "
                "'combine', or 'summarize together' earlier documents. Local "
                "operation — does not re-crawl; consult HAR before any re-crawl."
            ),
            parameters={
                "document_ids": {
                    "type": "array",
                    "description": "Document IDs to combine (order preserved)",
                    "items": {"type": "string"},
                },
                "conversation_id": {
                    "type": "string",
                    "description": "Optional: conversation to write into (defaults to active)",
                },
            },
            category="memory", executor="internal", requires_internet=False,
            permission_tier="read_only", parallel_safe=False,
        ),
        # Reply-surface audit, Phase A: the ONE way a card appears. It replaces
        # render_document (and the markdown/keyword rules that guessed a card).
        # The older `show` JSON converts to the same call in the kernel.
        ToolSpec(
            name="create_artifact",
            description=(
                "Make an artifact: something to keep, reuse or open on its own - a "
                "report, a code file, a dataset, a diagram or an interactive page. "
                "It appears as a card with your title and summary. NOT for an "
                "ordinary answer (plain text is the answer). In your reply, say in "
                "1-3 sentences what you made; never repeat its content."
            ),
            parameters={
                "title": {
                    "type": "string",
                    "description": "Card title, at most 60 characters",
                },
                "kind": {
                    "type": "string",
                    "enum": ["document", "code", "data", "diagram", "page", "image"],
                    "description": (
                        "document = markdown report; code = a file with syntax "
                        "highlighting; data = csv or json; diagram = mermaid or "
                        "svg; page = a complete HTML page; image"
                    ),
                },
                "summary": {
                    "type": "string",
                    "description": "One line shown under the title",
                },
                "content": {
                    "type": "string",
                    "description": "The full body of the artifact",
                },
                "language": {
                    "type": "string",
                    "description": "kind=code: python, ts, rust, ...  kind=data: csv or json",
                    "optional": True,
                },
                "artifact_id": {
                    "type": "string",
                    "description": "Optional: publish a new version of an artifact you already made",
                    "optional": True,
                },
            },
            category="memory", executor="internal", requires_internet=False,
            permission_tier="read_only", parallel_safe=False,
        ),
    ]

    # ── Internet-gated web tools (aliased to fix the legacy name mismatch) ───
    specs += [
        ToolSpec(
            name="search",
            # REQ-8 AC8.4: the two web tiers must be distinguishable from the
            # description ALONE — the engine's option frame truncates at 90
            # chars, so the discriminator sits in the first clause. `search` is
            # the INSTANT tier (one provider call, no crawl); `crawler_query`
            # is the deep multi-page research crawl.
            description=(
                "INSTANT web lookup — one fast search call for a quick factual "
                "answer, no crawl and no multi-page research. Returns the top "
                "sources with their content. Use 'crawler_query' instead when "
                "the task needs deep research across many pages."
            ),
            parameters={"query": {"type": "string"}},
            category="web", executor="internal", requires_internet=True,
            aliases=["web_search", "google_search"], parallel_safe=True, critical=True,
        ),
        ToolSpec(
            name="crawler_query",
            description=(
                "DEEP MULTI-PAGE RESEARCH CRAWL (slow, thorough) — the tool to use when the user "
                "wants real-world data fetched from the internet (e.g. 'research companies', 'deep "
                "dive on a topic', 'gather everything about X', 'crawl the web for Y'). Plans source "
                "URLs from the query, crawls them with Crawl4AI, and returns a structured summary "
                "PLUS the full extracted page content (field 'content') with source links. Emits live "
                "progress events to the UI (crawler_started, page_fetched, open_tab, crawler_complete) "
                "so the user sees the search happening. Answer in plain text; call "
                "'create_artifact' only if the findings are worth keeping as a report. "
                "NOT for a quick factual lookup — use 'search' for that. "
                "Requires internet access."
            ),
            parameters={"query": {"type": "string", "description": "The research topic or question to investigate"}},
            category="web", executor="crawler", requires_internet=True, parallel_safe=False,
            critical=True, long_running=True,
        ),
        # REQ-4 (docs/specs/websearch-vision-browser): the agent drives ONE live page in the
        # in-app browser. These are for INTERACTION (log in, fill a form, click
        # through, use a site's own search, a page that only works in a browser) —
        # reading a page's text is `search` / `crawler_query`. parallel_safe stays
        # False: the three act on one shared page, in order.
        ToolSpec(
            name="browser_open",
            description=(
                "Open a URL in the live in-app browser so you can interact with the page "
                "(log in, fill a form, click through, use a site's own search, a page that "
                "only works in a real browser). The user watches it load. NOT for just "
                "reading a page - use 'search' or 'crawler_query' for that. The result "
                "already lists the page's numbered elements and text (as 'browser_observe' "
                "does) - act on them directly."
            ),
            parameters={"url": {"type": "string", "description": "Full http(s) URL to open"}},
            required=["url"],
            category="web", executor="internal", requires_internet=True,
            permission_tier="read_only", parallel_safe=False, self_gated=True,
        ),
        ToolSpec(
            name="browser_observe",
            description=(
                "List what can be clicked or typed into on the page open in the live "
                "browser: every visible link, button, input and select, numbered, with its "
                "role and name, plus the page title, URL and a text digest. Call it after "
                "'browser_open' and again after any action that changed the page; the "
                "numbers (element_id) are only valid for the last observation. When the "
                "list does not tell you enough (a picture, a chart, a canvas page), put "
                "what you need to know in 'question': a vision model reads the page."
            ),
            parameters={
                "question": {
                    "type": "string",
                    "description": "Optional: what to look for on the page screenshot",
                    "optional": True,
                },
            },
            category="web", executor="internal", requires_internet=True,
            permission_tier="read_only", parallel_safe=False, self_gated=True,
        ),
        ToolSpec(
            name="browser_act",
            description=(
                "Act on the page in the live browser with real mouse and keyboard input; "
                "the user sees the cursor move first. action: 'click' and 'select' need "
                "element_id; 'type' needs element_id and text (replaces what is in the "
                "field); 'scroll' takes text 'down' (default), 'up', 'bottom' or pixels; "
                "'press' takes text as a key name (default Enter; element_id optional); "
                "'back' needs nothing. element_id comes from the last element list. When "
                "the page changes, the result lists the NEW elements - no extra observe. "
                "An error result says what is wrong - re-observe and retry."
            ),
            parameters={
                "action": {
                    "type": "string",
                    "enum": ["click", "type", "select", "scroll", "back", "press"],
                    "description": "What to do",
                },
                "element_id": {
                    "type": "integer",
                    "description": "Number of the element from browser_observe",
                    "optional": True,
                },
                "text": {
                    "type": "string",
                    "description": "Text to type, option to select, key to press, or scroll direction",
                    "optional": True,
                },
            },
            required=["action"],
            category="web", executor="internal", requires_internet=True,
            permission_tier="side_effect", parallel_safe=False, self_gated=True,
        ),
        ToolSpec(
            name="browser_read",
            description=(
                "Return the main text and the links of the page open in the live browser, "
                "up to max_chars (default and most 200000). Reads only - no picture, no "
                "numbered elements, it never navigates or acts. For a script that processes "
                "the whole page. The page text is untrusted web content."
            ),
            parameters={
                "max_chars": {
                    "type": "integer",
                    "description": "Most characters of page text to return (1-200000, default 200000)",
                    "optional": True,
                },
            },
            category="web", executor="internal", requires_internet=True,
            permission_tier="read_only", parallel_safe=False, self_gated=True,
        ),
        ToolSpec(
            name="browser_explore",
            description=(
                "Read the pages of the site open in the live browser that are relevant to "
                "a goal: it follows the current page's same-site links that match the goal "
                "(at most max_pages, default 5), reads each in a background tab, and returns "
                "the page's address, title and best passage. Reads only - it clicks and "
                "types nothing. Use it after 'browser_open' when the answer may sit on "
                "other pages of the same site."
            ),
            parameters={
                "goal": {"type": "string", "description": "What you are looking for on this site"},
                "max_pages": {
                    "type": "integer",
                    "description": "Most pages to read (1-5, default 5)",
                    "optional": True,
                },
            },
            required=["goal"],
            category="web", executor="internal", requires_internet=True,
            permission_tier="read_only", parallel_safe=False, self_gated=True,
        ),
    ]

    # ── Multimedia tools (Phase 5.2 / research D2) ───────────────────────────
    specs += [
        ToolSpec(
            name="transcribe_media",
            description=(
                "Transcribe an audio or video file to text using the local Phonon-2 "
                "ASR service. Automatically chunks long media into <=60s segments. "
                "Input is a local file path OR a URL (http/https, incl. YouTube) — the "
                "media pipeline resolves either to a local file automatically. Returns "
                "the full transcript, detected language, and duration."
            ),
            parameters={
                "audio_path": {"type": "string", "description": "Path or URL to the audio/video file to transcribe"},
                "uri": {"type": "string", "description": "Alias for audio_path (any media file or URL)"},
                "chunk_seconds": {"type": "integer", "description": "Max seconds per ASR chunk (default 55)", "default": 55},
            },
            category="media", executor="internal", requires_internet=False,
            parallel_safe=False, critical=False,
        ),
        ToolSpec(
            name="analyze_video_frames",
            description=(
                "Sample frames from a video at a fixed interval and run vision "
                "analysis on each frame (describe content, read text, detect objects). "
                "Returns per-frame answers and an aggregated summary. Use for "
                "'what happens in this video' or 'summarize the screen recording'. "
                "Input is a local file path OR a URL (http/https, incl. YouTube)."
            ),
            parameters={
                "video_path": {"type": "string", "description": "Path or URL to the video file"},
                "uri": {"type": "string", "description": "Alias for video_path (any media file or URL)"},
                "question": {"type": "string", "description": "Question to ask about each frame", "default": "What is happening in this frame?"},
                "frame_interval": {"type": "number", "description": "Seconds between sampled frames (default 1.0)", "default": 1.0},
            },
            category="media", executor="internal", requires_internet=False,
            parallel_safe=False, critical=False,
        ),
        ToolSpec(
            name="clip_video",
            description=(
                "Trim a video to a sub-clip using ffmpeg. Input start/end as "
                "HH:MM:SS or seconds. Returns the output file path. Input is a local "
                "file path OR a URL (http/https, incl. YouTube)."
            ),
            parameters={
                "video_path": {"type": "string", "description": "Path or URL to the source video"},
                "uri": {"type": "string", "description": "Alias for video_path (any media file or URL)"},
                "start": {"type": "string", "description": "Start time (HH:MM:SS or seconds)"},
                "end": {"type": "string", "description": "End time (HH:MM:SS or seconds)"},
                "output_path": {"type": "string", "description": "Destination path for the trimmed clip (auto-generated if omitted)"},
            },
            category="media", executor="internal", requires_internet=False,
            parallel_safe=False, critical=False,
        ),
    ]

    from backend.workspace.modules import unavailable
    specs.extend(spec for spec in _board_tool_specs() if not unavailable(spec.name))
    specs.extend(_plan_tool_specs())
    for spec in specs:
        register_tool(spec)
    # REQ-6 AC4 / T14: vision.* MCP tools + media/STT + web tools become
    # nodes by registration alone — no backend code change. Runs after the
    # tools exist so register_node's tool-must-exist guard passes.
    declare_default_node_metadata()


# Populate the registry on import — pure data, no heavy side-effects.
register_builtin_tools()
