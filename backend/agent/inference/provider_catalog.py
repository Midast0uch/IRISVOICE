"""
Provider Model Catalog — Single Source of Truth for available models per provider.

Provides comprehensive, up-to-date model lists for all supported cloud & local AI providers,
including Venice AI, OpenCodeGo, Cerebras, Chutes, CommandCode, Cohere, OpenAI, Anthropic, DeepSeek,
Groq, Mistral, Together, NVIDIA, Inception Labs, SubQ, OpenRouter, LM Studio, and Ollama.
"""

from __future__ import annotations

from typing import Dict, List, Optional

PROVIDER_MODEL_CATALOG: Dict[str, List[Dict[str, str]]] = {
    # Refreshed 2026-12-06 from each provider's live GET /models (or its docs where the list needs a key we
    # lack). Rule for every list: the first entry is the default (get_default_model_for_provider); ids the
    # provider no longer lists stay in an "older ids" tail so a saved config that names one still resolves.
    "venice": [
        {"id": "kimi-k3-1-pro", "name": "Kimi K3.1 Pro"},
        {"id": "claude-fable-5-2", "name": "Claude Fable 5.2"},
        {"id": "openai-gpt-62-sol", "name": "GPT-6.2 Sol"},
        {"id": "openai-gpt-62-astra", "name": "GPT-6.2 Astra"},
        {"id": "openai-gpt-61-terra", "name": "GPT-6.1 Terra"},
        {"id": "qwen-4-max", "name": "Qwen 4 Max"},
        {"id": "qwen-4-35b-a3b", "name": "Qwen 4 35B A3B"},
        {"id": "minimax-m4", "name": "MiniMax M4"},
        {"id": "minimax-m3-1-flash", "name": "MiniMax M3.1 Flash"},
        {"id": "deepseek-v4-1-flash-1017", "name": "DeepSeek V4.1 Flash"},
        {"id": "gemini-4-neon", "name": "Gemini 4 Neon"},
        {"id": "gemini-4-argon", "name": "Gemini 4 Argon"},
        {"id": "inkling-2-mini", "name": "Inkling 2 Mini"},
        {"id": "muse-spark-open", "name": "Muse Spark Open"},
        {"id": "hy4", "name": "Hy4"},
        # Older ids (still resolvable, no longer listed by the API).
        {"id": "default", "name": "Default (Venice Recommended)"},
        {"id": "default_reasoning", "name": "Default Reasoning (DeepSeek R1)"},
        {"id": "default_code", "name": "Default Code (Qwen Coder)"},
        {"id": "inkling", "name": "Inkling 975B MoE (Thinking Machines Lab)"},
        {"id": "gpt-5.6-terra-pro", "name": "GPT-5.6 Terra Pro"},
        {"id": "terra", "name": "Terra (Alias)"},
        {"id": "deepseek-r1-671b", "name": "DeepSeek R1 671B"},
        {"id": "deepseek-v3", "name": "DeepSeek V3"},
        {"id": "llama-3.3-70b", "name": "Llama 3.3 70B"},
        {"id": "qwen-2.5-72b", "name": "Qwen 2.5 72B"},
        {"id": "dolphin-2.9.2-qwen2-72b", "name": "Venice Uncensored (Dolphin Qwen 72B)"},
        {"id": "qwen-2.5-coder-32b", "name": "Qwen 2.5 Coder 32B"},
        {"id": "llama-3.2-3b", "name": "Llama 3.2 3B"},
        {"id": "mistral-3b-venice", "name": "Mistral 3B Venice Edition"},
    ],
    # Live list from https://opencode.ai/zen/go/v1/models (2026-12-06). Decision, embedding and
    # contributor-only ids are left out (not chat models for a role).
    "opencodego": [
        {"id": "deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash"},
        {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro"},
        {"id": "glm-5.4", "name": "GLM-5.4"},
        {"id": "glm-5.3-flash", "name": "GLM-5.3-Flash"},
        {"id": "glm-5.3", "name": "GLM-5.3"},
        {"id": "minimax-m4", "name": "MiniMax M4"},
        {"id": "minimax-m3.1-flash", "name": "MiniMax M3.1 Flash"},
        {"id": "minimax-m3", "name": "MiniMax-M3"},
        {"id": "qwen4-max", "name": "Qwen4 Max"},
        {"id": "qwen3.8-max", "name": "Qwen3.8 Max"},
        {"id": "qwen3.8-flash", "name": "Qwen3.8 Flash"},
        {"id": "qwen3.7-plus", "name": "Qwen3.7 Plus"},
        {"id": "kimi-k3.1-pro", "name": "Kimi K3.1 Pro"},
        {"id": "kimi-k3", "name": "Kimi K3"},
        {"id": "grok-4.7", "name": "Grok 4.7"},
        {"id": "gpt-6-luna", "name": "GPT-6 Luna"},
        {"id": "gpt-5.6-luna", "name": "GPT-5.6 Luna"},
        {"id": "claude-haiku-5-5", "name": "Claude Haiku 5.5"},
        {"id": "gemini-4-argon", "name": "Gemini 4 Argon"},
        {"id": "mimo-v2.6-pro", "name": "MiMo-V2.6-Pro"},
        {"id": "mimo-v2.6-flash", "name": "MiMo-V2.6-Flash"},
        {"id": "longcat-2.5", "name": "LongCat-2.5"},
        {"id": "step-5", "name": "Step 5"},
        {"id": "hy4", "name": "Hy4"},
        {"id": "hy4-flash", "name": "Hy4 Flash"},
        {"id": "hy4-preview", "name": "Hy4 preview"},
        {"id": "hy3", "name": "Hy3"},
        {"id": "subq-savant-1.4-free", "name": "SubQ Savant 1.4 (free)"},
        {"id": "iceman-contributor-free", "name": "Iceman Contributor Free"},
        {"id": "muse-spark-1.3-contributor", "name": "Muse Spark 1.3 Contributor"},
        {"id": "muse-spark-1.2-contributor", "name": "Muse Spark 1.2 Contributor"},
        # Older ids (still resolvable, no longer listed by the API).
        {"id": "glm-5.2", "name": "GLM-5.2"},
        {"id": "kimi-k2.7-code", "name": "Kimi K2.7 Code"},
        {"id": "longcat-2.0", "name": "LongCat-2.0"},
        {"id": "step-5-preview", "name": "Step 5 Preview"},
        {"id": "beam-free", "name": "Beam Free"},
        {"id": "deepseek-v4-flash", "name": "DeepSeek V4 Flash"},
        {"id": "deepseek-v3", "name": "DeepSeek V3"},
        {"id": "deepseek-r1", "name": "DeepSeek R1"},
        {"id": "luna", "name": "Luna Code (Alias)"},
        {"id": "kimi-k2.7", "name": "Kimi K2.7"},
        {"id": "kimi-k2.6", "name": "Kimi K2.6"},
        {"id": "qwen3.7-max", "name": "Qwen3.7 Max"},
        {"id": "qwen3-32b", "name": "Qwen3 32B"},
        {"id": "glm-5.1", "name": "GLM 5.1"},
        {"id": "minimax-m2.7", "name": "MiniMax M2.7"},
    ],
    # api-docs.deepseek.com (2026-12-06): deepseek-v4-pro and deepseek-flash; deepseek-v4-flash is retired and
    # DeepSeek routes it to deepseek-flash.
    "deepseek": [
        {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro"},
        {"id": "deepseek-flash", "name": "DeepSeek Flash"},
        # Older ids (still resolvable or routed by DeepSeek).
        {"id": "deepseek-v4", "name": "DeepSeek V4 (Flagship)"},
        {"id": "deepseek-v4-flash", "name": "DeepSeek V4 Flash (routes to deepseek-flash)"},
        {"id": "deepseek-reasoner", "name": "DeepSeek R1 (Reasoner)"},
        {"id": "deepseek-chat", "name": "DeepSeek V3 / V3.2 (Chat)"},
        {"id": "deepseek-r1-zero", "name": "DeepSeek R1 Zero"},
        {"id": "deepseek-coder", "name": "DeepSeek Coder V2"},
        {"id": "deepseek-r1", "name": "DeepSeek R1 (Alias)"},
        {"id": "deepseek-v3", "name": "DeepSeek V3 (Alias)"},
    ],
    # inference-docs.cerebras.ai (2026-12-06): the two models on shared inference.
    "cerebras": [
        {"id": "gpt-oss-120b", "name": "GPT OSS 120B (Recommended)"},
        {"id": "qwen-3.8-27b", "name": "Qwen 3.8 27B"},
        # Older ids (still resolvable on some accounts, no longer listed).
        {"id": "zai-glm-4.7", "name": "Z.ai GLM 4.7"},
        {"id": "qwen-3-235b-instruct", "name": "Qwen 3 235B Instruct"},
        {"id": "qwen-3-235b-thinking", "name": "Qwen 3 235B Thinking"},
        {"id": "qwen-3-32b", "name": "Qwen 3 32B"},
        {"id": "llama-3.3-70b", "name": "Llama 3.3 70B"},
        {"id": "llama-3.1-70b", "name": "Llama 3.1 70B"},
        {"id": "llama-3.1-8b", "name": "Llama 3.1 8B"},
        {"id": "deepseek-r1-distill-llama-70b", "name": "DeepSeek R1 70B"},
    ],
    # Live list from https://llm.chutes.ai/v1/models (2026-12-06).
    "chutes": [
        {"id": "deepseek-ai/DeepSeek-V4.1-Flash-1017", "name": "DeepSeek V4.1 Flash"},
        {"id": "deepseek-ai/DeepSeek-V4-Pro-0813", "name": "DeepSeek V4 Pro"},
        {"id": "moonshotai/Kimi-K3-TEE", "name": "Kimi K3 TEE"},
        {"id": "moonshotai/Kimi-K2.7-Code", "name": "Kimi K2.7 Code"},
        {"id": "zai-org/GLM-5.3", "name": "GLM 5.3"},
        {"id": "zai-org/GLM-5.2-TEE", "name": "GLM 5.2 TEE"},
        {"id": "Qwen/Qwen4-Max", "name": "Qwen 4 Max"},
        {"id": "Qwen/Qwen4-35B-A3B-TEE", "name": "Qwen 4 35B A3B TEE"},
        {"id": "Qwen/Qwen3.8-27B-TEE", "name": "Qwen 3.8 27B TEE"},
        {"id": "Qwen/Qwen3.5-397B-A17B-TEE", "name": "Qwen 3.5 397B TEE"},
        {"id": "thinkingmachines/Inkling-2-Mini-TEE", "name": "Inkling 2 Mini TEE"},
        {"id": "google/gemma-4-31B-turbo-TEE", "name": "Gemma 4 31B Turbo TEE"},
        {"id": "deepseek-ai/DeepSeek-V3.2-TEE", "name": "DeepSeek V3.2 TEE"},
        {"id": "zai-org/GLM-5.1-TEE", "name": "GLM 5.1 TEE"},
        {"id": "moonshotai/Kimi-K2.6-TEE", "name": "Kimi K2.6 TEE"},
        # Older ids (still resolvable, no longer listed by the API).
        {"id": "deepseek-ai/DeepSeek-V3", "name": "DeepSeek V3"},
        {"id": "deepseek-ai/DeepSeek-R1", "name": "DeepSeek R1"},
        {"id": "Qwen/Qwen3.5-397B", "name": "Qwen 3.5 397B"},
        {"id": "Qwen/Qwen3-32B-TEE", "name": "Qwen3 32B TEE"},
    ],
    "commandcode": [
        {"id": "gpt-5.5", "name": "GPT-5.5"},
        {"id": "gpt-5.4", "name": "GPT-5.4"},
        {"id": "gpt-5.4-mini", "name": "GPT-5.4 Mini"},
        {"id": "gpt-5.3-codex", "name": "GPT-5.3 Codex"},
        {"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6"},
        {"id": "claude-opus-4-7", "name": "Claude Opus 4.7"},
        {"id": "claude-haiku-4-5-20251001", "name": "Claude Haiku 4.5"},
        {"id": "moonshotai/Kimi-K2.6", "name": "Kimi K2.6"},
        {"id": "zai-org/GLM-5.1", "name": "GLM 5.1"},
    ],
    "clinepass": [
        # VERIFIED against docs.cline.bot/getting-started/clinepass 2026-09-04.
        # OpenAI-compatible (https://api.cline.bot/api/v1, Bearer CLINE_API_KEY).
        # First entry is upstream's defaultModelId (cline-pass/kimi-k3).
        {"id": "cline-pass/kimi-k3", "name": "Kimi K3 (Recommended)"},
        {"id": "cline-pass/kimi-k2.7-code", "name": "Kimi K2.7 Code"},
        {"id": "cline-pass/kimi-k2.6", "name": "Kimi K2.6"},
        {"id": "cline-pass/glm-5.3", "name": "GLM-5.3"},
        {"id": "cline-pass/glm-5.2", "name": "GLM-5.2"},
        {"id": "cline-pass/deepseek-v4-pro", "name": "DeepSeek V4 Pro"},
        {"id": "cline-pass/deepseek-v4-flash", "name": "DeepSeek V4 Flash"},
        {"id": "cline-pass/mimo-v2.5", "name": "MiMo-V2.5"},
        {"id": "cline-pass/mimo-v2.5-pro", "name": "MiMo-V2.5-Pro"},
        {"id": "cline-pass/minimax-m3", "name": "MiniMax M3"},
        {"id": "cline-pass/qwen3.8-max", "name": "Qwen3.8 Max"},
        {"id": "cline-pass/qwen3.7-max", "name": "Qwen3.7 Max"},
        {"id": "cline-pass/qwen3.7-plus", "name": "Qwen3.7 Plus"},
    ],
    # docs.cohere.com/docs/models (2026-12-06).
    "cohere": [
        {"id": "command-a-plus-05-2026", "name": "Command A+ (latest)"},
        {"id": "command-a-reasoning-08-2025", "name": "Command A Reasoning"},
        {"id": "command-a-vision-07-2025", "name": "Command A Vision"},
        {"id": "command-a-translate-08-2025", "name": "Command A Translate"},
        {"id": "command-a-03-2025", "name": "Command A"},
        {"id": "north-mini-code-1.0", "name": "North Mini Code 1.0"},
        {"id": "command-r-plus-08-2024", "name": "Command R+"},
        {"id": "command-r-08-2024", "name": "Command R"},
        {"id": "command-r7b-12-2024", "name": "Command R7B"},
        {"id": "c4ai-aya-expanse-32b", "name": "Aya Expanse 32B"},
        # Older ids (deprecated by Cohere; kept so a saved config still resolves).
        {"id": "command-r-plus", "name": "Command R+ (Alias)"},
        {"id": "command-r", "name": "Command R (Alias)"},
    ],
    # platform.openai.com/docs/models (2026-12-06).
    "openai": [
        {"id": "gpt-6.2-astra", "name": "GPT-6.2 Astra"},
        {"id": "gpt-6.2-sol", "name": "GPT-6.2 Sol"},
        {"id": "gpt-6.1-terra", "name": "GPT-6.1 Terra"},
        {"id": "gpt-6-luna", "name": "GPT-6 Luna"},
        # Older ids (still resolvable).
        {"id": "gpt-5.5", "name": "GPT-5.5"},
        {"id": "gpt-5.4", "name": "GPT-5.4"},
        {"id": "gpt-5.4-mini", "name": "GPT-5.4 Mini"},
        {"id": "o4-mini", "name": "o4-mini"},
        {"id": "o3", "name": "o3"},
        {"id": "o3-mini", "name": "o3-mini"},
        {"id": "o1", "name": "o1"},
        {"id": "o1-mini", "name": "o1-mini"},
        {"id": "o1-preview", "name": "o1-preview"},
        {"id": "gpt-4o", "name": "GPT-4o"},
        {"id": "gpt-4o-mini", "name": "GPT-4o Mini"},
        {"id": "gpt-4.5-preview", "name": "GPT-4.5 Preview"},
        {"id": "gpt-4-turbo", "name": "GPT-4 Turbo"},
    ],
    # The Claude 5 family (2026-12-06).
    "anthropic": [
        {"id": "claude-opus-5-5", "name": "Claude Opus 5.5"},
        {"id": "claude-fable-5-2", "name": "Claude Fable 5.2"},
        {"id": "claude-sonnet-5-5", "name": "Claude Sonnet 5.5"},
        {"id": "claude-haiku-5-5", "name": "Claude Haiku 5.5"},
        # Older ids (still resolvable).
        {"id": "claude-opus-5", "name": "Claude Opus 5"},
        {"id": "claude-sonnet-5", "name": "Claude Sonnet 5"},
        {"id": "claude-opus-4", "name": "Claude Opus 4"},
        {"id": "claude-sonnet-4", "name": "Claude Sonnet 4"},
        {"id": "claude-3-7-sonnet-20250219", "name": "Claude 3.7 Sonnet (Reasoning)"},
        {"id": "claude-3-7-sonnet", "name": "Claude 3.7 Sonnet (Alias)"},
        {"id": "claude-3-5-sonnet-20241022", "name": "Claude 3.5 Sonnet"},
        {"id": "claude-3-5-haiku-20241022", "name": "Claude 3.5 Haiku"},
        {"id": "claude-3-opus-20240229", "name": "Claude 3 Opus"},
    ],
    # console.groq.com/docs/models (2026-12-06): production first, then preview.
    "groq": [
        {"id": "openai/gpt-oss-120b", "name": "GPT-OSS 120B"},
        {"id": "openai/gpt-oss-20b", "name": "GPT-OSS 20B"},
        {"id": "llama-3.3-70b-versatile", "name": "Llama 3.3 70B Versatile"},
        {"id": "llama-3.1-8b-instant", "name": "Llama 3.1 8B Instant"},
        {"id": "qwen/qwen3.8-27b", "name": "Qwen 3.8 27B (preview)"},
        {"id": "minimaxai/minimax-m2.7", "name": "MiniMax M2.7 (preview)"},
        {"id": "meta-models/muse-spark-open", "name": "Muse Spark Open (preview)"},
        # Older ids (retired by Groq; kept so a saved config still resolves).
        {"id": "deepseek-r1-distill-llama-70b", "name": "DeepSeek R1 Distill Llama 70B"},
        {"id": "qwen-2.5-coder-32b", "name": "Qwen 2.5 Coder 32B"},
        {"id": "gemma2-9b-it", "name": "Gemma 2 9B"},
    ],
    # docs.mistral.ai (2026-12-06): the -latest aliases follow Large 4, Small 4, Magistral and Ministral 3.
    "mistral": [
        {"id": "mistral-large-latest", "name": "Mistral Large 4"},
        {"id": "mistral-small-latest", "name": "Mistral Small 4"},
        {"id": "magistral-medium-latest", "name": "Magistral Medium (reasoning)"},
        {"id": "magistral-small-latest", "name": "Magistral Small (reasoning)"},
        {"id": "ministral-8b-latest", "name": "Ministral 8B"},
        {"id": "ministral-3b-latest", "name": "Ministral 3B"},
        {"id": "pixtral-large-latest", "name": "Pixtral Large"},
        {"id": "codestral-latest", "name": "Codestral"},
        {"id": "mistral-embed", "name": "Mistral Embed"},
    ],
    # api.together.ai/models (2026-12-06).
    "together": [
        {"id": "deepseek-ai/DeepSeek-V4.1-Flash", "name": "DeepSeek V4.1 Flash"},
        {"id": "moonshotai/Kimi-K3.1-Pro", "name": "Kimi K3.1 Pro"},
        {"id": "moonshotai/Kimi-K3", "name": "Kimi K3"},
        {"id": "Qwen/Qwen4-Max", "name": "Qwen 4 Max"},
        {"id": "zai-org/GLM-5.3", "name": "GLM 5.3"},
        {"id": "zai-org/GLM-5.3-Flash", "name": "GLM 5.3 Flash"},
        {"id": "MiniMaxAI/MiniMax-M3.1-Flash", "name": "MiniMax M3.1 Flash"},
        {"id": "meta-models/Muse-Spark-Open-816B-A42B", "name": "Muse Spark Open 816B"},
        # Older ids (still resolvable).
        {"id": "deepseek-ai/DeepSeek-R1", "name": "DeepSeek R1"},
        {"id": "deepseek-ai/DeepSeek-V3", "name": "DeepSeek V3"},
        {"id": "meta-llama/Llama-3.3-70B-Instruct-Turbo", "name": "Llama 3.3 70B Turbo"},
        {"id": "Qwen/Qwen2.5-72B-Instruct-Turbo", "name": "Qwen 2.5 72B Turbo"},
        {"id": "Qwen/Qwen2.5-Coder-32B-Instruct", "name": "Qwen 2.5 Coder 32B"},
    ],
    "nvidia": [
        # owner's picks 2026-10-02 (NVIDIA NIM model ids)
        {"id": "deepseek-ai/deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash"},
        {"id": "z-ai/glm-5.3-flash", "name": "GLM 5.3 Flash"},
        {"id": "moonshotai/kimi-k3", "name": "Kimi K3"},
        {"id": "google/gemma-4-31b-it", "name": "Gemma 4 31B IT"},
        # newer, from integrate.api.nvidia.com/v1/models (2026-12-06)
        {"id": "moonshotai/kimi-k3.1-pro", "name": "Kimi K3.1 Pro"},
        {"id": "minimaxai/minimax-m3.1-flash", "name": "MiniMax M3.1 Flash"},
        {"id": "mistralai/mistral-large-4-1t-a52b", "name": "Mistral Large 4"},
        {"id": "nvidia/nemotron-3-ultra-550b-a55b", "name": "Nemotron 3 Ultra 550B"},
        {"id": "nvidia/nemotron-3.5-super-vl-120b-a12b", "name": "Nemotron 3.5 Super VL 120B"},
        {"id": "nvidia/nemotron-3.5-lightning-30b-a3b", "name": "Nemotron 3.5 Lightning 30B"},
        {"id": "thinkingmachines/inkling-2-small", "name": "Inkling 2 Small"},
        {"id": "stepfun-ai/step-5-preview", "name": "Step 5 Preview"},
    ],
    "inceptionlabs": [
        # docs.inceptionlabs.ai/get-started/models (2026-10-02); both support tool calling.
        # mercury-3: Inception's /models lists it with context_length 1000000 (2026-10-26) - the
        # window the kernel and the context pill take from that list (api_context_window).
        {"id": "mercury-3", "name": "Mercury 3"},
        {"id": "mercury-2.5", "name": "Mercury 2.5"},
        {"id": "mercury-2", "name": "Mercury 2"},
    ],
    # SubQ (docs.subq.ai/endpoints/models-api, 2026-12-06). subq-savant-1.4: preview, 4M-token window, always
    # reasons, function calling, temperature fixed at 1. subq-savant-latest is its alias. subq-snap-* serve the
    # Decisions API only (not chat), and subq-snap-1.2 / subq-preview / subq-1p2-medium are deprecated.
    "subq": [
        {"id": "subq-savant-1.4", "name": "SubQ Savant 1.4 (preview, 4M context)"},
        {"id": "subq-savant-latest", "name": "SubQ Savant (latest alias)"},
    ],
    # Live list from https://openrouter.ai/api/v1/models (2026-12-06). Free models first: the first is the default.
    "openrouter": [
        {"id": "nvidia/nemotron-3-ultra-550b-a55b:free", "name": "Nemotron 3 Ultra 550B (free)"},
        {"id": "nvidia/nemotron-3.5-super-vl:free", "name": "Nemotron 3.5 Super VL (free)"},
        {"id": "google/gemma-4-31b-it:free", "name": "Gemma 4 31B (free)"},
        {"id": "liquid/lfm-3-1.7b:free", "name": "LFM 3 1.7B (free)"},
        {"id": "openai/gpt-6.2-astra", "name": "GPT-6.2 Astra"},
        {"id": "openai/gpt-6.2-sol", "name": "GPT-6.2 Sol"},
        {"id": "anthropic/claude-opus-5.5", "name": "Claude Opus 5.5"},
        {"id": "anthropic/claude-fable-5.2", "name": "Claude Fable 5.2"},
        {"id": "anthropic/claude-sonnet-5.5", "name": "Claude Sonnet 5.5"},
        {"id": "google/gemini-4-neon", "name": "Gemini 4 Neon"},
        {"id": "z-ai/glm-5.4", "name": "GLM 5.4"},
        {"id": "minimax/minimax-m4", "name": "MiniMax M4"},
        {"id": "moonshotai/kimi-k3.1-pro", "name": "Kimi K3.1 Pro"},
        {"id": "deepseek/deepseek-v4.1-flash-1017", "name": "DeepSeek V4.1 Flash"},
        {"id": "deepseek/deepseek-v4-pro-0813", "name": "DeepSeek V4 Pro"},
        {"id": "qwen/qwen4-max", "name": "Qwen 4 Max"},
        {"id": "qwen/qwen4-35b-a3b", "name": "Qwen 4 35B A3B"},
        {"id": "thinkingmachines/inkling-2-mini", "name": "Inkling 2 Mini"},
        {"id": "stepfun/step-5", "name": "Step 5"},
        {"id": "amazon/ergo-1.0", "name": "Ergo 1.0"},
        # Older ids (still resolvable or no longer listed).
        {"id": "poolside/laguna-xs-2.1:free", "name": "Poolside Laguna XS 2.1 (free)"},
        {"id": "poolside/laguna-s-2.1:free", "name": "Poolside Laguna S 2.1 (free)"},
        {"id": "nvidia/nemotron-3-super-120b-a12b:free", "name": "Nemotron 3 Super 120B (free)"},
        {"id": "deepseek/deepseek-r1", "name": "DeepSeek R1"},
        {"id": "deepseek/deepseek-chat", "name": "DeepSeek V3"},
        {"id": "anthropic/claude-3.7-sonnet", "name": "Claude 3.7 Sonnet"},
        {"id": "anthropic/claude-3.5-sonnet", "name": "Claude 3.5 Sonnet"},
        {"id": "openai/gpt-4o", "name": "GPT-4o"},
        {"id": "openai/o3-mini", "name": "o3-mini"},
        {"id": "openai/o1", "name": "o1"},
        {"id": "google/gemini-2.0-flash-001", "name": "Gemini 2.0 Flash"},
        {"id": "meta-llama/llama-3.3-70b-instruct", "name": "Llama 3.3 70B"},
        {"id": "qwen/qwen-2.5-coder-32b-instruct", "name": "Qwen 2.5 Coder 32B"},
    ],
    "lmstudio": [
        {"id": "local-model", "name": "Currently Loaded Model"},
        {"id": "deepseek-r1-distill-qwen-7b", "name": "DeepSeek R1 Distill Qwen 7B"},
        {"id": "deepseek-r1-distill-llama-8b", "name": "DeepSeek R1 Distill Llama 8B"},
        {"id": "llama-3.3-70b-instruct", "name": "Llama 3.3 70B Instruct"},
        {"id": "llama-3.2-3b-instruct", "name": "Llama 3.2 3B Instruct"},
        {"id": "llama-3.1-8b-instruct", "name": "Llama 3.1 8B Instruct"},
        {"id": "mistral-7b-instruct-v0.3", "name": "Mistral 7B Instruct"},
        {"id": "qwen2.5-7b-instruct", "name": "Qwen 2.5 7B Instruct"},
        {"id": "qwen2.5-coder-32b-instruct", "name": "Qwen 2.5 Coder 32B Instruct"},
    ],
    "ollama": [
        # ── Cloud models (run on ollama.com, proxied via the local server) ──
        # From ollama.com's live cloud list (2026-12-06). Local tag format: a cloud id gets ":cloud", or "-cloud"
        # after an existing tag (gemma4:31b -> gemma4:31b-cloud). REMOVED 2026-12-06 as retired (not in the cloud
        # list; nemotron-3-nano and glm-5.1 answered "model not found", kimi-k2.5 and kimi-k2-thinking fail
        # /api/show): nemotron-3-nano:30b-cloud, glm-5.1:cloud, kimi-k2.5:cloud, kimi-k2-thinking:cloud.
        # The cloud models need an ollama.com account with cloud usage (a 402 means none is left).
        {"id": "gpt-oss:120b-cloud", "name": "GPT-OSS (120B, cloud)"},
        {"id": "gemma4:31b-cloud", "name": "Gemma 4 (31B, cloud)"},
        {"id": "gpt-oss:20b-cloud", "name": "GPT-OSS (20B, cloud)"},
        {"id": "glm-5.4:cloud", "name": "GLM 5.4 (cloud)"},
        {"id": "glm-5.3:cloud", "name": "GLM 5.3 (cloud)"},
        {"id": "glm-5.3-flash:cloud", "name": "GLM 5.3 Flash (cloud)"},
        {"id": "glm-5.2:cloud", "name": "GLM 5.2 (cloud)"},
        {"id": "kimi-k3.1-pro:cloud", "name": "Kimi K3.1 Pro (cloud)"},
        {"id": "kimi-k3:cloud", "name": "Kimi K3 (cloud)"},
        {"id": "kimi-k2.7-code:cloud", "name": "Kimi K2.7 Code (cloud)"},
        {"id": "kimi-k2.6:cloud", "name": "Kimi K2.6 (cloud)"},
        {"id": "deepseek-v4-pro:0813-cloud", "name": "DeepSeek V4 Pro (cloud)"},
        {"id": "deepseek-v4.1-flash:cloud", "name": "DeepSeek V4.1 Flash (cloud)"},
        {"id": "deepseek-v4.1-flash:1017-cloud", "name": "DeepSeek V4.1 Flash 1017 (cloud)"},
        {"id": "minimax-m3:cloud", "name": "MiniMax M3 (cloud)"},
        {"id": "minimax-m3.1-flash:cloud", "name": "MiniMax M3.1 Flash (cloud)"},
        {"id": "mimo-v2.6-pro:cloud", "name": "MiMo V2.6 Pro (cloud)"},
        {"id": "mimo-v2.6-flash:cloud", "name": "MiMo V2.6 Flash (cloud)"},
        {"id": "nemotron-3-ultra:cloud", "name": "Nemotron 3 Ultra (cloud)"},
        {"id": "nemotron-3-super:cloud", "name": "Nemotron 3 Super (cloud)"},
        {"id": "mistral-large-4:cloud", "name": "Mistral Large 4 (cloud)"},
        {"id": "inkling-2-small:cloud", "name": "Inkling 2 Small (cloud)"},
        {"id": "muse-spark-open:cloud", "name": "Muse Spark Open (cloud)"},
        {"id": "hy4:cloud", "name": "Hy4 (cloud)"},
        {"id": "ergo:cloud", "name": "Ergo (cloud)"},
        {"id": "beam:cloud", "name": "Beam (cloud)"},
        {"id": "clef:27b-cloud", "name": "Clef (27B, cloud)"},
        # ── Local models (run on this machine) ──
        {"id": "deepseek-r1:7b", "name": "DeepSeek R1 (7B)"},
        {"id": "deepseek-r1:8b", "name": "DeepSeek R1 (8B)"},
        {"id": "deepseek-r1:14b", "name": "DeepSeek R1 (14B)"},
        {"id": "deepseek-r1:32b", "name": "DeepSeek R1 (32B)"},
        {"id": "deepseek-r1:70b", "name": "DeepSeek R1 (70B)"},
        {"id": "deepseek-v3", "name": "DeepSeek V3"},
        {"id": "llama3.3", "name": "Llama 3.3 (70B)"},
        {"id": "llama3.2", "name": "Llama 3.2 (3B)"},
        {"id": "llama3.2:1b", "name": "Llama 3.2 (1B)"},
        {"id": "llama3.1", "name": "Llama 3.1 (8B)"},
        {"id": "llama3.1:70b", "name": "Llama 3.1 (70B)"},
        {"id": "qwen2.5:7b", "name": "Qwen 2.5 (7B)"},
        {"id": "qwen2.5:32b", "name": "Qwen 2.5 (32B)"},
        {"id": "qwen2.5-coder", "name": "Qwen 2.5 Coder"},
        {"id": "mistral", "name": "Mistral 7B"},
        {"id": "mixtral", "name": "Mixtral 8x7B"},
        {"id": "phi4", "name": "Phi-4 (14B)"},
        {"id": "codellama", "name": "Code Llama"},
        # ── Models present on this machine (from `ollama list`) ──
        {"id": "granite3.3:8b", "name": "Granite 3.3 (8B)"},
        {"id": "ibm/granite3.3:2b-base", "name": "Granite 3.3 (2B base)"},
        {"id": "openbmb/minicpm-o4.5:latest", "name": "MiniCPM-O 4.5"},
        {"id": "koiiLlama:latest", "name": "Koii Llama"},
    ],
}


# Models the user added to a provider (inference.extra_models in the app config, 2026-12-06): appended to the
# provider's catalog wherever it is read, so they show in the Brain/Tool lists and pass the catalog check.
_extra_models: Optional[Dict[str, List[str]]] = None


def set_extra_models(extra: Dict[str, List[str]]) -> None:
    global _extra_models
    _extra_models = {str(k).lower().strip(): [str(m) for m in (v or []) if m] for k, v in (extra or {}).items()}


def extra_models() -> Dict[str, List[str]]:
    if _extra_models is None:
        try:
            from backend.iris_config import load_config

            set_extra_models(load_config().inference.extra_models)
        except Exception:  # noqa: BLE001 - the shipped catalog still works
            set_extra_models({})
    return dict(_extra_models or {})


def merged_catalog() -> Dict[str, List[Dict[str, str]]]:
    """PROVIDER_MODEL_CATALOG with the user's added models appended (marked user=True)."""
    out = {k: list(v) for k, v in PROVIDER_MODEL_CATALOG.items()}
    for pid, models in extra_models().items():
        have = {m.get("id") for m in out.get(pid, [])}
        out.setdefault(pid, [])
        out[pid] += [{"id": m, "name": m, "user": True} for m in models if m not in have]
    return out


def get_catalog_for_provider(provider_id: Optional[str]) -> List[Dict[str, str]]:
    """Return model catalog for a given provider id (shipped + user-added), falling back to empty list if unknown."""
    if not provider_id:
        return []
    p = provider_id.lower().strip()
    return merged_catalog().get(p, [])


def get_default_model_for_provider(provider_id: Optional[str]) -> Optional[str]:
    """Return the first (recommended) model id for *provider_id*, or None.

    Used when a provider instance is registered without a model: a provider
    whose ``model`` is empty makes every downstream "which model?" resolution
    fall through to whatever value the caller happened to be carrying — which
    is how a freshly-selected provider ended up wearing the PREVIOUS
    provider's model id.
    """
    cat = get_catalog_for_provider(provider_id)
    return cat[0]["id"] if cat else None


def model_belongs_to_provider(
    provider_id: Optional[str], model_id: Optional[str]
) -> bool:
    """True when *model_id* is offered by *provider_id*.

    A provider with NO catalog entry (local:<stem>, ollama at runtime, a custom
    endpoint) accepts anything — absence of a catalog is not evidence that a
    model is wrong. Callers must only enforce this for providers whose catalog
    is authoritative (the hosted API presets), never for local servers where the
    catalog is a suggestion list.
    """
    if not model_id:
        return False
    cat = get_catalog_for_provider(provider_id)
    if not cat:
        return True
    return any(m.get("id") == model_id for m in cat)


# ── Context windows the API providers publish (their own /models list) ─────
#
# An API model missing from the kernel's _KNOWN_CONTEXT_WINDOWS table fell to
# the 8192 default, while a local model gets its real loaded n_ctx. Eval runs
# 2026-10-02: Brain mercury-2.5 (Inception publishes 260000) and OpenRouter
# nemotron-3-super (262144) were both budgeted as 8192. OpenRouter and
# Inception publish `context_length` in GET {base}/models; OpenRouter's
# `top_provider.context_length` is the window actually served. NVIDIA
# publishes none (its models keep the table/default).
#
# The kernel only READS this cache (no network inside a window lookup); the
# gateway fills it off the answer path at startup and on every role bind.
_API_WINDOWS: Dict[str, Dict[str, int]] = {}  # base url -> {model id: tokens}
_API_WINDOWS_FETCHING: set = set()
# The same /models list states what each model takes as INPUT (OpenRouter
# `architecture.input_modalities`). An API Brain/tool that publishes image
# input serves vision itself (router tier 1/2) instead of the small local VLM
# fallback; before this only a hand table (openai/anthropic/gemini) counted (V9).
_API_VISION: Dict[str, Dict[str, bool]] = {}  # base url -> {model id: takes images}


def published_image_input(entry) -> Optional[bool]:
    """What a /models entry PUBLISHES about image input: True, False, or None
    when it says nothing. Never raises."""
    try:
        if not isinstance(entry, dict):
            return None
        arch = entry.get("architecture")
        # A model that publishes its OUTPUT and it is not text cannot answer a
        # chat vision call, whatever it reads. d1-2B publishes input
        # text/image/video and output ["decisions"]: vision discovery took it
        # for a chat vision server and every look got a 501 from
        # /v1/chat/completions - 233 failed looks on 2026-11-20 alone, the step
        # reading "Vision unavailable" (found 2026-11-27).
        if isinstance(arch, dict) and isinstance(arch.get("output_modalities"), list):
            if "text" not in [str(m).lower() for m in arch["output_modalities"]]:
                return False
        if isinstance(arch, dict) and isinstance(arch.get("input_modalities"), list):
            return "image" in [str(m).lower() for m in arch["input_modalities"]]
        # OpenCode Zen publishes {"modalities": {"input": ["text", "image/png",
        # ...], "output": ["text"]}} - MIME types in a dict. Read as "says
        # nothing" until 2026-11-27, so the configured deepseek-v4.1-flash
        # (which sees: named the probe colours, described a screenshot) was
        # never offered as the vision model.
        mods = entry.get("modalities")
        if isinstance(mods, dict) and isinstance(mods.get("input"), list):
            out = mods.get("output")
            if isinstance(out, list) and "text" not in [str(m).lower() for m in out]:
                return False
            return any(str(m).lower() == "image" or str(m).lower().startswith("image/")
                       for m in mods["input"])
        for key in ("input_modalities", "modalities"):
            if isinstance(entry.get(key), list):
                return "image" in [str(m).lower() for m in entry[key]]
        caps = entry.get("capabilities")
        if isinstance(caps, list) and caps:
            caps_l = [str(c).lower() for c in caps]
            return "vision" in caps_l or "multimodal" in caps_l
    except Exception:  # noqa: BLE001 - unreadable metadata says nothing
        return None
    return None


def api_published_vision(base_url: str, model: Optional[str]) -> Optional[bool]:
    """Whether *model* at *base_url* published image input (None = unknown)."""
    if not base_url or not model:
        return None
    return (_API_VISION.get(base_url.rstrip("/")) or {}).get(model)


def api_context_window(base_url: str, model: Optional[str]) -> Optional[int]:
    """Window *model* has at the provider behind *base_url*, if it published one."""
    if not base_url or not model:
        return None
    return (_API_WINDOWS.get(base_url.rstrip("/")) or {}).get(model)


def _fetch_api_windows(provider_id: str, base_url: str, api_key: str) -> None:
    import logging
    import time

    import httpx

    from backend.utils.ssl_context import get_ssl_context

    log = logging.getLogger(__name__)
    t0 = time.monotonic()
    try:
        _hdrs = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        # OpenCode Zen (opencodego) refuses a request without a session header,
        # and its edge (Cloudflare) refuses a request without a browser
        # signature: both answers were 403 on 2026-11-02/03. The same two
        # headers make the chat call work (see transport.py).
        if "opencode.ai" in base_url:
            import uuid as _uuid

            _hdrs["x-opencode-session"] = _uuid.uuid4().hex
            _hdrs["User-Agent"] = "iris-voice/1.0"
        r = httpx.get(f"{base_url}/models", timeout=10.0, verify=get_ssl_context(),
                      headers=_hdrs)
        if r.status_code != 200:
            log.warning("[ctx_window] provider=%s %s/models answered %d - API windows stay unknown",
                        provider_id, base_url, r.status_code)
            return
        windows: Dict[str, int] = {}
        vision: Dict[str, bool] = {}
        for m in r.json().get("data") or []:
            if not isinstance(m, dict):
                continue
            top = m.get("top_provider") if isinstance(m.get("top_provider"), dict) else {}
            n = top.get("context_length") or m.get("context_length")
            if isinstance(m.get("id"), str) and isinstance(n, int) and n > 0:
                windows[m["id"]] = n
            sees = published_image_input(m)
            if isinstance(m.get("id"), str) and sees is not None:
                vision[m["id"]] = sees
        _API_WINDOWS[base_url] = windows
        _API_VISION[base_url] = vision
        log.info("[ctx_window] provider=%s published windows for %d model(s), "
                 "input modalities for %d (%d take images) in %.1fs",
                 provider_id, len(windows), len(vision), sum(vision.values()),
                 time.monotonic() - t0)
    except Exception as exc:  # noqa: BLE001 - a lookup aid; the table/default still apply
        log.warning("[ctx_window] provider=%s %s/models failed: %s", provider_id, base_url, exc)
    finally:
        _API_WINDOWS_FETCHING.discard(base_url)


# -- The public model catalog (2026-11-23) --------------------------------------
# Several providers publish no window in /models (opencodego, clinepass, nvidia,
# cohere, cerebras: measured). models.dev is the list OpenCode itself reads; it
# states each model's window per PROVIDER. Exact ids only, never a name guess.
# One GET of a public file (nothing of the user's goes out), kept on disk a day.
_CATALOG_URL = "https://models.dev/api.json"
_CATALOG_TTL_S = 24 * 3600.0
_CATALOG_IDS = {  # our provider id -> its ids there, in order (default: its own)
    "opencodego": ("opencode-go", "opencode"), "clinepass": ("cline-pass",),
    "inceptionlabs": ("inception",), "together": ("togetherai",), "gemini": ("google",),
}
# What THIS account is served, when it is less than the model's window: Cerebras
# answered 402 to everything above its free tier (2026-09-05, the kernel table).
_ACCOUNT_CAPS = {("cerebras", "qwen-3.8-27b"): 64_000}
_CATALOG_WINDOWS: Dict[str, Dict[str, int]] = {}  # id there -> {model: tokens}
_CATALOG_STATE = {"fetching": False}


def _catalog_path():
    from pathlib import Path

    return Path(__file__).resolve().parents[3] / "data" / "model_windows.json"


def catalog_window(provider_id: str, model: Optional[str]) -> Optional[int]:
    """Window the public catalog states for *model* at *provider_id* (cache only)."""
    if not provider_id or not model:
        return None
    for cid in _CATALOG_IDS.get(provider_id, (provider_id,)):
        n = (_CATALOG_WINDOWS.get(cid) or {}).get(model)
        if n:
            return min(n, _ACCOUNT_CAPS.get((provider_id, model), n))
    return None


def _fetch_catalog() -> None:
    import json
    import logging
    import os

    import httpx

    from backend.utils.ssl_context import get_ssl_context

    log = logging.getLogger(__name__)
    try:
        r = httpx.get(_CATALOG_URL, timeout=30.0, verify=get_ssl_context())
        r.raise_for_status()
        raw = r.json()
        # a local server's window is what it was loaded with, never a list's
        wanted = {c for p in PROVIDER_MODEL_CATALOG if p not in ("lmstudio", "ollama") for c in _CATALOG_IDS.get(p, (p,))}
        out = {}
        for cid in wanted:
            models = (raw.get(cid) or {}).get("models") or {}
            out[cid] = {m: n for m, v in models.items()
                        if isinstance(n := ((v or {}).get("limit") or {}).get("context"), int) and n > 0}
        out = {k: v for k, v in out.items() if v}
        if not out:
            raise ValueError("no known provider in the catalog")
        _CATALOG_WINDOWS.update(out)
        path = _catalog_path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(out), encoding="utf-8")
        os.replace(tmp, path)
        log.info("[ctx_window] catalog: %d models of %d providers", sum(map(len, out.values())), len(out))
    except Exception as exc:  # noqa: BLE001 - a lookup aid; the last copy, the table and the default still apply
        log.warning("[ctx_window] catalog not refreshed: %r", exc)
    finally:
        _CATALOG_STATE["fetching"] = False


def _ensure_catalog() -> None:
    """Load the kept copy now (a small file); refresh it on a daemon thread when old."""
    import json
    import threading
    import time

    path = _catalog_path()
    fresh = False
    try:
        if not _CATALOG_WINDOWS and path.exists():
            _CATALOG_WINDOWS.update(json.loads(path.read_text(encoding="utf-8")))
        fresh = path.exists() and time.time() - path.stat().st_mtime < _CATALOG_TTL_S
    except Exception as exc:  # noqa: BLE001 - an unreadable copy is fetched again
        import logging

        logging.getLogger(__name__).warning("[ctx_window] kept catalog unreadable: %r", exc)
    if not (fresh and _CATALOG_WINDOWS) and not _CATALOG_STATE["fetching"]:
        _CATALOG_STATE["fetching"] = True
        threading.Thread(target=_fetch_catalog, name="ctx-window-catalog", daemon=True).start()


def _fetch_ollama_windows(base_url: str) -> None:
    """Ollama's own list states each model's window. Only its CLOUD models count: a
    local model gets the window we ask for (options.num_ctx), and that is memory."""
    import logging

    import httpx

    log = logging.getLogger(__name__)
    try:
        r = httpx.get(f"{base_url}/api/tags", timeout=5.0)
        r.raise_for_status()
        _API_WINDOWS[base_url] = {
            m["name"]: n for m in r.json().get("models") or []
            if m.get("remote_host") and m.get("name")
            and isinstance(n := (m.get("details") or {}).get("context_length"), int) and n > 0}
        log.info("[ctx_window] ollama published windows for %d cloud model(s)", len(_API_WINDOWS[base_url]))
    except Exception as exc:  # noqa: BLE001 - no Ollama server: the table and default apply
        log.info("[ctx_window] ollama %s not read: %r", base_url, exc)
    finally:
        _API_WINDOWS_FETCHING.discard(base_url)


def prefetch_api_windows(instances) -> None:
    """Fill the window cache for the API and Ollama *instances* on daemon threads.

    Never blocks on the network and never raises; one fetch per provider base URL
    per process.
    """
    import threading

    _ensure_catalog()

    try:
        from backend.agent.inference.keyring import get_secret
        from backend.agent.inference.provider import ProviderKind
    except Exception:  # noqa: BLE001
        return
    for inst in instances or []:
        try:
            if inst is None or inst.kind not in (ProviderKind.API, ProviderKind.OLLAMA) or not inst.api_base_url:
                continue
            base = inst.api_base_url.rstrip("/")
            if base in _API_WINDOWS or base in _API_WINDOWS_FETCHING:
                continue
            _API_WINDOWS_FETCHING.add(base)
            if inst.kind == ProviderKind.OLLAMA:
                threading.Thread(target=_fetch_ollama_windows, args=(base,),
                                 name="ctx-window-ollama", daemon=True).start()
                continue
            key = (inst.api_key or get_secret(inst.id) or "").strip()
            threading.Thread(target=_fetch_api_windows, args=(inst.id, base, key),
                             name=f"ctx-window-{inst.id}", daemon=True).start()
        except Exception:  # noqa: BLE001
            continue
