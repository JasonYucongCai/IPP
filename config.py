# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
╔══════════════════════════════════════════════════════════════════════════════╗
║                    Codex Local — Configuration Module                       ║
║                                                                            ║
║  Responsible for:                                                          ║
║    1. Loading environment variables from the `.env` file                   ║
║    2. Providing a centralized Config class with all app settings           ║
║    3. Validating that required credentials are present                     ║
║    4. Masking secrets for safe display in logs/UI                          ║
║                                                                            ║
║  DeepSeek V4 API (as of July 2026):                                        ║
║    • Base URL:      https://api.deepseek.com                               ║
║    • Models:        deepseek-v4-pro, deepseek-v4-flash                     ║
║    • Context:       1,000,000 tokens (1M)                                  ║
║    • Max output:    384,000 tokens (384K)                                  ║
║    • Pricing (pro): $0.435/1M input, $0.87/1M output                      ║
║    • Pricing (flash): $0.14/1M input, $0.28/1M output                     ║
║                                                                            ║
║  ⚠️  deepseek-chat & deepseek-reasoner deprecated on 2026-07-24!          ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

import os
import json
import subprocess
from pathlib import Path
from dotenv import load_dotenv

# ──────────────────────────────────────────────────────────────────────────────
# 1. Load the .env file
# ──────────────────────────────────────────────────────────────────────────────
# The .env file lives in the LLMs/ folder (alongside LLM provider configs).
# We use `override=True` so that any already-set system env vars take priority.
# ──────────────────────────────────────────────────────────────────────────────

ENV_PATH = Path(__file__).resolve().parent / "LLMs" / ".env"
load_dotenv(dotenv_path=ENV_PATH, override=True)


class Config:
    """
    Centralized application configuration — the single source of truth.

    All settings are read from environment variables (loaded from .env).
    Every part of the application imports Config instead of reading
    os.getenv() directly, ensuring consistency.

    Usage:
        from config import Config

        if Config.validate():
            client = OpenAI(
                api_key=Config.DEEPSEEK_API_KEY,
                base_url=Config.DEEPSEEK_BASE_URL,
            )
    """

    # ══════════════════════════════════════════════════════════════════════════
    # DeepSeek API Settings
    # ══════════════════════════════════════════════════════════════════════════

    DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")

    DEEPSEEK_BASE_URL: str = os.getenv(
        "DEEPSEEK_BASE_URL",
        "https://api.deepseek.com"
    )

    DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")

    DEEPSEEK_THINKING: str = os.getenv("DEEPSEEK_THINKING", "low")

    AVAILABLE_MODELS = [
        {"id": "deepseek-v4-pro",   "name": "DeepSeek V4 Pro",
         "desc": "Most capable — $0.435/$0.87 per 1M tokens"},
        {"id": "deepseek-v4-flash", "name": "DeepSeek V4 Flash",
         "desc": "Fast & affordable — $0.14/$0.28 per 1M tokens"},
    ]

    _active_model: str = None

    @classmethod
    def get_model(cls) -> str:
        """Get the currently active model (supports runtime switching)."""
        if cls._active_model is None:
            cls._active_model = cls.DEEPSEEK_MODEL
        return cls._active_model

    @classmethod
    def set_model(cls, model_id: str) -> bool:
        """Switch the active model at runtime."""
        valid_ids = [m["id"] for m in cls.AVAILABLE_MODELS]
        if model_id in valid_ids:
            cls._active_model = model_id
            return True
        return False

    # ══════════════════════════════════════════════════════════════════════════
    # Pushover Notification Settings (optional)
    # ══════════════════════════════════════════════════════════════════════════

    PUSHOVER_USER: str = os.getenv("PUSHOVER_USER", "")
    PUSHOVER_TOKEN: str = os.getenv("PUSHOVER_TOKEN", "")

    # ══════════════════════════════════════════════════════════════════════════
    # Alternative API (SCNET / Silicon Cloud)
    # ══════════════════════════════════════════════════════════════════════════

    SCNET_API_KEY: str = os.getenv("SCNET_API_KEY", "")

    # ══════════════════════════════════════════════════════════════════════════
    # Application Settings
    # ══════════════════════════════════════════════════════════════════════════

    WORKSPACE_ROOT: Path = Path(__file__).resolve().parent

    MAX_TOKENS: int = int(os.getenv("MAX_TOKENS", "8192"))

    TEMPERATURE: float = float(os.getenv("TEMPERATURE", "0.3"))

    # ══════════════════════════════════════════════════════════════════════════
    # Conda Environment Management
    # ══════════════════════════════════════════════════════════════════════════

    CONDA_BASE: str = os.getenv("CONDA_BASE", r"C:\Users\xuanh\anaconda3")
    _active_env: str = None
    _envs_cache: list = None

    @classmethod
    def get_active_env(cls) -> str:
        """Get the currently active conda environment name (or '' for system default)."""
        if cls._active_env is None:
            cls._active_env = os.getenv("CODEX_CONDA_ENV", "")
        return cls._active_env

    @classmethod
    def set_active_env(cls, env_name: str) -> bool:
        """Switch the active conda environment. Empty string = system default."""
        if env_name == "" or cls.get_available_envs_dict().get(env_name):
            cls._active_env = env_name
            return True
        return False

    @classmethod
    def get_available_envs(cls) -> list:
        """Return [{'id':'env_name','path':'C:/...','active':bool}, ...]."""
        envs = cls.get_available_envs_dict()
        active = cls.get_active_env()
        result = [{"id": "", "name": "System (no conda)", "active": active == ""}]
        seen = set()
        for name, path in sorted(envs.items()):
            if name not in seen:
                seen.add(name)
                result.append({"id": name, "name": name, "path": path, "active": active == name})
        return result

    @classmethod
    def get_available_envs_dict(cls) -> dict:
        """Return {name: path} for all conda environments."""
        if cls._envs_cache is not None:
            return cls._envs_cache
        try:
            conda_exe = Path(cls.CONDA_BASE) / "Scripts" / "conda.exe"
            if not conda_exe.exists():
                conda_exe = "conda"
            r = subprocess.run(
                [str(conda_exe), "env", "list", "--json"],
                capture_output=True, timeout=10
            )
            data = json.loads(r.stdout.decode('utf-8', errors='replace'))
            envs = {}
            for path_str, info in data.get("envs_details", {}).items():
                name = info.get("name", Path(path_str).name)
                envs[name] = path_str
            cls._envs_cache = envs
            return envs
        except Exception:
            cls._envs_cache = {"base": str(Path(cls.CONDA_BASE))}
            return cls._envs_cache

    @classmethod
    def get_conda_activate_prefix(cls) -> str:
        """Return the shell prefix to activate the current conda env, or ''."""
        env = cls.get_active_env()
        if not env:
            return ""
        envs = cls.get_available_envs_dict()
        path = envs.get(env, "")
        if path:
            conda_exe = Path(cls.CONDA_BASE) / "Scripts" / "conda.exe"
            conda_cmd = str(conda_exe) if conda_exe.exists() else "conda"
            return f'"{conda_cmd}" run -n {env} '
        return ""

    # ══════════════════════════════════════════════════════════════════════════
    # Validation & Display Helpers
    # ══════════════════════════════════════════════════════════════════════════

    @classmethod
    def validate(cls) -> bool:
        """Check that all required configuration is present before starting."""
        if not cls.DEEPSEEK_API_KEY:
            print("[ERROR] DEEPSEEK_API_KEY not set in .env")
            print("         Get a key at: https://platform.deepseek.com/api_keys")
            print("         Then add it to your .env file as:")
            print("         DEEPSEEK_API_KEY=sk-...")
            return False
        return True

    @classmethod
    def display(cls):
        """Print the current configuration to stdout with secrets masked."""

        def mask(s: str) -> str:
            return s[:8] + "***" + s[-4:] if len(s) > 12 else "***"

        print(f"  Model:      {cls.DEEPSEEK_MODEL}")
        print(f"  Base URL:   {cls.DEEPSEEK_BASE_URL}")
        print(f"  API Key:    {mask(cls.DEEPSEEK_API_KEY)}")
        print(f"  Workspace:  {cls.WORKSPACE_ROOT}")
        print(f"  Max Tokens: {cls.MAX_TOKENS}")
        print(f"  Temperature:{cls.TEMPERATURE}")
        print(f"  Pushover:   {'✅ Configured' if cls.PUSHOVER_USER and cls.PUSHOVER_TOKEN else '❌ Not configured'}")
