# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for the IRIS backend (scripts/start-backend.py → iris-backend.exe)
#
# Build with:
#   cd IRISVOICE
#   pyinstaller scripts/build/iris-backend.spec
#
# Output: dist/iris-backend/   (one-directory mode with _internal/)
#
# scripts/build/build_backend.py copies this folder to
# src-tauri/resources/iris-backend/, which tauri.conf.json ships as a resource.
# One-file mode was rejected because it extracted ~900 MB to %TEMP% on every
# launch and took minutes to start.
#
# Runtime configuration, model files, and data JSON are copied into _internal/
# by build_backend.py after PyInstaller finishes.

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

# SPECPATH is injected by PyInstaller. This spec lives in scripts/build/.
PROJECT_ROOT = Path(SPECPATH).resolve().parents[1]

block_cipher = None

# ── Hidden imports ─────────────────────────────────────────────────────────────
# FastAPI, Starlette, and Uvicorn rely heavily on dynamic imports that PyInstaller
# cannot detect statically.

hidden_imports = [
    # ASGI / server
    'uvicorn', 'uvicorn.main', 'uvicorn.config', 'uvicorn.lifespan',
    'uvicorn.lifespan.on', 'uvicorn.lifespan.off',
    'uvicorn.protocols', 'uvicorn.protocols.http',
    'uvicorn.protocols.http.auto', 'uvicorn.protocols.http.h11_impl',
    'uvicorn.protocols.http.httptools_impl',
    'uvicorn.protocols.websockets', 'uvicorn.protocols.websockets.auto',
    'uvicorn.protocols.websockets.websockets_impl',
    'uvicorn.protocols.websockets.wsproto_impl',
    'uvicorn.loops', 'uvicorn.loops.auto', 'uvicorn.loops.asyncio',
    'uvicorn.logging', 'uvicorn.middleware', 'uvicorn.middleware.proxy_headers',

    # FastAPI / Starlette
    'fastapi', 'starlette', 'starlette.routing', 'starlette.middleware',
    'starlette.middleware.cors', 'starlette.middleware.base',
    'starlette.staticfiles', 'starlette.responses', 'starlette.requests',
    'starlette.websockets', 'starlette.background', 'starlette.exceptions',

    # Pydantic
    'pydantic', 'pydantic.v1', 'pydantic_core',
    'pydantic.deprecated', 'pydantic.functional_validators',

    # Encoding / HTTP internals
    'h11', 'httptools', 'anyio', 'anyio.abc', 'anyio._backends._asyncio',
    'sniffio', 'idna', 'multipart', 'python_multipart',

    # dotenv
    'dotenv',

    # Audio
    'pvporcupine', 'pyaudio', 'sounddevice', 'numpy', 'scipy',
    'scipy.signal', 'scipy.io', 'scipy.io.wavfile',

    # STT
    'faster_whisper', 'RealtimeSTT',

    # TTS. The Pocket-TTS worker runs through the frozen `-m` dispatcher in
    # start-backend.py, so PyInstaller cannot discover these imports from the
    # server entry point alone.
    'pyttsx3', 'pyttsx3.drivers', 'pyttsx3.drivers.sapi5',
    'backend.audio.tts_worker', 'pocket_tts', 'torch',
    'safetensors', 'safetensors.torch', 'sentencepiece', 'huggingface_hub',

    # Crypto / keyring
    'cryptography', 'keyring', 'keyring.backends',
    'keyring.backends.Windows',

    # OpenAI / Anthropic clients
    'openai', 'anthropic',

    # Board tools loaded dynamically by the agent
    'backend.workspace.scene_tools', 'backend.workspace.video_tools', 'playwright.sync_api',
    'manifold3d', 'OCP.OCP', 'backend.workspace.forge', 'trimesh', 'fontTools.pens.basePen',

    # Memory / DB
    'sqlite3', 'sqlcipher3',

    # Utils
    'requests', 'aiofiles', 'psutil', 'PIL', 'mss', 'pyautogui',
    'websockets', 'websockets.legacy', 'websockets.server',

    # IRIS backend packages — collected as datas below, but list them as
    # hidden imports too so PyInstaller walks them for transitive deps.
    'backend', 'backend.main', 'backend.agent', 'backend.voice',
    'backend.audio', 'backend.memory', 'backend.gateway', 'backend.security',
    'backend.mcp', 'backend.tools', 'backend.utils', 'backend.vision',
    'backend.config', 'backend.core', 'backend.state_manager',
    'backend.ws_manager', 'backend.iris_gateway',
]

# Collect all submodules for packages that use dynamic plugin loading
for pkg in ['uvicorn', 'starlette', 'fastapi', 'pyttsx3', 'keyring', 'pocket_tts']:
    hidden_imports += collect_submodules(pkg)

# ── Data files ─────────────────────────────────────────────────────────────────
datas = []

# The entire backend/ Python package (source files needed at import time)
# A share build (build_backend.py --release) points IRIS_BACKEND_SRC at a
# staged copy holding git-tracked files only; the default copies backend/ from
# disk, including ignored logs, sessions and databases (private builds only).
import os as _os
datas += [(_os.environ.get('IRIS_BACKEND_SRC') or str(PROJECT_ROOT / 'backend'), 'backend')]

# Porcupine resources (built-in keyword .ppn files)
try:
    import pvporcupine
    pvp_path = Path(pvporcupine.__file__).parent
    datas += [(str(pvp_path / 'resources'), 'pvporcupine/resources')]
except Exception:
    pass

# Collect pydantic JSON schema data and Pocket-TTS model configuration.
datas += collect_data_files('pydantic')
datas += collect_data_files('pocket_tts')
# Patchright registers hooks with Playwright's module names. In that environment
# PyInstaller picked up patchright/driver only, so Playwright had no node.exe.
datas += collect_data_files('playwright', subdir='driver', include_py_files=True)

# ── Analysis ───────────────────────────────────────────────────────────────────
a = Analysis(
    [str(PROJECT_ROOT / 'scripts' / 'start-backend.py')],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[str(PROJECT_ROOT / 'pyinstaller_hooks')],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Exclude heavy optional deps that aren't needed at runtime in the exe.
        # torch is REQUIRED: backend/audio/tts_worker.py loads Pocket-TTS with
        # the CPU torch wheel. Excluding it leaves /health at 503 forever.
        'torchvision', 'torchaudio',
        'transformers',
        'matplotlib', 'IPython', 'notebook', 'jupyter',
        'tkinter', 'wx',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,  # one-directory mode: files live in _internal/
    name='iris-backend',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,          # no console window — backend runs silently
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(PROJECT_ROOT / 'src-tauri' / 'icons' / 'icon.ico'),  # reuse the Tauri app icon
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='iris-backend',
)
