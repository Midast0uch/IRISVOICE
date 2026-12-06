"""
Provider definitions for the inference routing layer.

ProviderKind enumerates the four transport families.
ProviderInstance is the canonical data object that pairs a logical provider
identity with its concrete kind, model name, and endpoint URL.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class ProviderKind(str, Enum):
    """Transport families that the InferenceRouter dispatches to."""

    API = "api"
    LOCAL_OPENAI = "local_openai"
    INPROCESS = "inprocess"
    OLLAMA = "ollama"


@dataclass
class ProviderInstance:
    """A named provider instance that can be bound to one or more roles.

    Attributes:
        id: Unique identifier for this instance (e.g. ``"cerebras"`` or
            ``"local:qwen3-9b"`` — never the bare literal ``"local"``).
        label: Human-readable label for UI display.
        kind: Which transport family to use.
        model: Default model name string (may be overridden per role).
        api_base_url: Base URL for API / LOCAL_OPENAI / OLLAMA transports.
        purpose: What the provider is for (``chat`` | ``embedding`` | ``rerank``).
            Defaults to ``chat``; non-chat providers are filtered out of the
            chat-model UI (Phase 4).
        loaded: Whether the model backing this (local) provider is currently
            loaded into memory. Additive to the payload (REQ-3 AC2).
        loading: Whether a load is in progress. Additive to the payload.
        vision_loaded: Whether a projector was ACTUALLY attached when this
            (local) provider's server was launched — never inferred from a
            sibling ``mmproj-*.gguf`` merely existing on disk (REQ-1 AC3 of
            docs/specs/unified-vision-routing). Defaults False. Set by the loader
            (T8), read by ``supports_vision()`` (T5); this field only carries
            the fact. Additive to the payload.
    """

    id: str
    label: str
    kind: ProviderKind
    model: Optional[str] = None
    api_base_url: str = ""
    api_key: str = ""
    purpose: str = "chat"
    loaded: bool = False
    loading: bool = False
    vision_loaded: bool = False

    def to_dict(self) -> dict:
        """Serialize to a JSON-friendly dict (enum → its string value).

        Additive: ``id`` / ``label`` / ``kind`` / ``model`` / ``api_base_url`` /
        ``has_key`` are retained (CT-F6) and ``loaded`` / ``loading`` /
        ``purpose`` are added. No credential or credential fragment is ever
        included.
        """
        # Resolve whether a credential exists: prefer an explicitly attached
        # key, else fall back to the secret store (legacy config keys are
        # persisted there keyed by provider id at router init).
        _has_key = bool(self.api_key)
        if not _has_key:
            try:
                from .keyring import get_secret
                _has_key = bool(get_secret(self.id))
            except Exception:
                pass
        return {
            "id": self.id,
            "label": self.label,
            "kind": self.kind.value,
            "model": self.model,
            "api_base_url": self.api_base_url,
            # Signal to the UI whether a credential is already configured for
            # this provider instance, so it can show "Key set" instead of a
            # blank input and allow Apply without re-entering the key.
            "has_key": _has_key,
            # Additive load-state + purpose fields (REQ-3 AC2, REQ-4 AC3).
            "loaded": self.loaded,
            "loading": self.loading,
            "purpose": self.purpose,
            # Additive vision-capability fact (REQ-1 AC3, docs/specs/unified-
            # vision-routing). True only when a projector was actually
            # attached at load time — never disk presence alone.
            "vision_loaded": self.vision_loaded,
        }


# Canonical list of supported providers. Single source of truth:
# the frontend sources its Provider dropdown from this list, and the backend
# derives the default api_base_url when a provider is selected in
# set_model_selection. `needs_key` distinguishes API providers (require an
# API key) from local OpenAI-compatible servers (LM Studio) which only need a
# base URL.
PROVIDER_PRESETS: list[dict] = [
    {"id": "openai", "label": "OpenAI", "kind": "api", "needs_key": True,
     "api_base_url": "https://api.openai.com/v1"},
    {"id": "cerebras", "label": "Cerebras", "kind": "api", "needs_key": True,
     "api_base_url": "https://api.cerebras.ai/v1"},
    {"id": "opencodego", "label": "OpenCodeGo", "kind": "api", "needs_key": True,
     "api_base_url": "https://opencode.ai/zen/go/v1"},
    {"id": "chutes", "label": "Chutes AI", "kind": "api", "needs_key": True,
     "api_base_url": "https://llm.chutes.ai/v1"},
    {"id": "cohere", "label": "Cohere", "kind": "api", "needs_key": True,
     "api_base_url": "https://api.cohere.ai/compatibility/v1"},
    {"id": "clinepass", "label": "ClinePass", "kind": "api", "needs_key": True,
     "api_base_url": "https://api.cline.bot/api/v1"},
    {"id": "deepseek", "label": "DeepSeek", "kind": "api", "needs_key": True,
     "api_base_url": "https://api.deepseek.com"},
    {"id": "anthropic", "label": "Anthropic", "kind": "api", "needs_key": True,
     "api_base_url": "https://api.anthropic.com/v1"},
    {"id": "venice", "label": "Venice AI", "kind": "api", "needs_key": True,
     "api_base_url": "https://api.venice.ai/api/v1"},
    # OpenAI-compatible; its model ids are already in provider_catalog.py
    # (owner 2026-10-02: a cloud Brain next to a local tool model).
    {"id": "openrouter", "label": "OpenRouter", "kind": "api", "needs_key": True,
     "api_base_url": "https://openrouter.ai/api/v1"},
    # Inception Labs (Mercury diffusion models), OpenAI-compatible. Owner
    # 2026-10-02: Mercury as the cloud Brain for eval C.
    {"id": "inceptionlabs", "label": "Inception Labs", "kind": "api", "needs_key": True,
     "api_base_url": "https://api.inceptionlabs.ai/v1"},
    # NVIDIA hosted NIM API (build.nvidia.com), OpenAI-compatible
    # (docs.api.nvidia.com: POST /v1/chat/completions). Owner 2026-10-02.
    {"id": "nvidia", "label": "NVIDIA", "kind": "api", "needs_key": True,
     "api_base_url": "https://integrate.api.nvidia.com/v1"},
    # SubQ (docs.subq.ai, 2026-12-06): OpenAI-compatible chat, Bearer key. Its chat model reasons on every
    # call and takes temperature 1 only (transport._FIXED_TEMPERATURE); subq-snap-* is a Decisions API, not chat.
    {"id": "subq", "label": "SubQ", "kind": "api", "needs_key": True,
     "api_base_url": "https://api.subq.ai/v1"},
    {"id": "lmstudio", "label": "LM Studio", "kind": "local_openai", "needs_key": False,
     "api_base_url": "http://localhost:1234"},
    {"id": "ollama", "label": "Ollama", "kind": "ollama", "needs_key": False,
     "api_base_url": "http://localhost:11434"},
    # Magnitude (magnitudedev/magnitude, Apache-2.0): a separate local engine the user installs and runs
    # (`magnitude serve`); IRIS only talks to its OpenAI-format API. It loads the model a request names
    # (ids from GET /inference/v1/models), so its models are added per user, not shipped here (2026-12-06).
    {"id": "magnitude", "label": "Magnitude (local engine)", "kind": "local_openai", "needs_key": False,
     "api_base_url": "http://127.0.0.1:10100/inference/v1"},
]


# ── User providers (2026-12-06, owner: "add new providers and their models ... without having to actually do it
# to the code", Personal and Developer mode alike). Kept in inference.custom_providers of the app config; joined
# with PROVIDER_PRESETS everywhere the list is read. Their keys use the same keyring as the built-in providers.
CUSTOM_PROVIDER_KINDS = ("api", "local_openai", "ollama")
_custom_presets: Optional[list[dict]] = None


def set_custom_providers(entries: list) -> None:
    """Replace the user providers (called at load and after every change)."""
    global _custom_presets
    builtin = {p["id"] for p in PROVIDER_PRESETS}
    out = []
    for e in entries or []:
        if not isinstance(e, dict) or e.get("id") in builtin or e.get("kind") not in CUSTOM_PROVIDER_KINDS:
            continue
        out.append({"id": str(e["id"]), "label": str(e.get("label") or e["id"]), "kind": e["kind"],
                    "needs_key": e["kind"] == "api", "api_base_url": str(e.get("api_base_url") or ""), "custom": True})
    _custom_presets = out


def custom_providers() -> list[dict]:
    if _custom_presets is None:
        try:
            from backend.iris_config import load_config

            set_custom_providers(load_config().inference.custom_providers)
        except Exception as exc:  # noqa: BLE001 - the built-in list still works; counted in the log
            logger.warning("[provider] user providers not loaded: %r", exc)
            set_custom_providers([])
    return list(_custom_presets or [])


def all_provider_presets() -> list[dict]:
    """The built-in presets, then the user's own providers."""
    return list(PROVIDER_PRESETS) + custom_providers()


def preset_kind(provider_id: Optional[str]) -> Optional[str]:
    """'api' | 'local_openai' | 'ollama' for a known provider id, else None."""
    for _p in all_provider_presets():
        if _p["id"] == provider_id:
            return _p.get("kind")
    return None


def get_provider_default_endpoint(provider_id: Optional[str]) -> Optional[str]:
    """Return the canonical default api_base_url for a provider preset id,
    or None if the provider is unknown / local-only. This is the dynamic
    resolution used when a provider is selected in set_model_selection and
    when the router re-applies config on restart — the URL always follows
    the provider id from the config, never a stale stored value."""
    if not provider_id:
        return None
    for _p in all_provider_presets():
        if _p["id"] == provider_id:
            return _p.get("api_base_url")
    return None


def register_builtin_encoder_providers() -> None:
    """Register the LFM2.5 encoder providers as non-chat, CPU-only providers
    (REQ-6 AC1/AC2/AC4). They are NOT bound to reasoning/tool_execution, so they
    can never serve as the user's brain or tool runner.

    Embedding-350M is always registered (purpose="embedding"). The ColBERT-350M
    rerank placeholder (IRIS_ENABLE_COLBERT) was REMOVED 2026-10-01 (owner): no
    model on disk, no caller of a "rerank" provider, no quality gate. Re-add it
    only when a measured retrieval gap needs it.
    """
    from .registry import get_provider_registry

    reg = get_provider_registry()

    if reg.get("embedding:lfm25-emb-350m") is None:
        reg.add(
            ProviderInstance(
                id="embedding:lfm25-emb-350m",
                label="LFM2.5 Embedding 350M",
                kind=ProviderKind.INPROCESS,
                model="LFM2.5-Embedding-350M",
                purpose="embedding",
            )
        )
