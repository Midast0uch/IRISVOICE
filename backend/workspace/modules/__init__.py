"""Built-in viewers and their existing ToolSpec names. Projects cannot add commands."""
import json
import logging
from pathlib import Path

_path = Path(__file__).resolve().parents[3] / "lib/workspace/modules/builtin.json"
_log = logging.getLogger(__name__)
try:
    _manifests = json.loads(_path.read_text(encoding="utf8"))
except (OSError, ValueError):
    _log.exception("[modules] cannot read built-in manifest %s", _path)
    _manifests = []

by_kind = {}
by_tool = {}
disabled = {}
for manifest in _manifests:
    name = manifest["id"]
    if "sidecar" in manifest:
        from backend.workspace.media.ffmpeg import MediaError, ffmpeg_bin

        try:
            if manifest["sidecar"]["command"] != ["ffmpeg"]:
                raise MediaError("Unknown built-in sidecar")
            ffmpeg_bin()
        except MediaError as exc:
            disabled[name] = str(exc)
            _log.warning("[modules] disabled module=%s reason=%s", name, exc)
    if name not in disabled:
        for kind in manifest["kinds"]:
            by_kind.setdefault(kind, name)
    for tool in manifest.get("tools", ()):
        by_tool[tool] = name


def unavailable(tool: str) -> str | None:
    if tool not in by_tool and tool.startswith(("video_", "image_", "scene_", "cad_", "page_", "project_", "preview_")):
        return "No installed workspace module declares this tool"
    return disabled.get(by_tool.get(tool))
