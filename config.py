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
from dotenv import dotenv_values, load_dotenv, set_key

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

    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "deepseek")
    LLM_PROTOCOL: str = os.getenv("LLM_PROTOCOL", "chat_completions")
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_BASE_URL: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o")
    LLM_ACTIVE_PROFILE: str = os.getenv("LLM_ACTIVE_PROFILE", "")

    @classmethod
    def _profiles(cls) -> dict:
        raw = dotenv_values(ENV_PATH).get("LLM_PROFILES")
        if raw:
            return json.loads(raw)
        return {
            f"{provider}-default": {"id": f"{provider}-default", "name": "Default",
                                    "provider": provider, **cls.get_provider_settings(provider)}
            for provider in ("deepseek", "openai")
            if cls.get_provider_settings(provider)["api_key"]
        }

    @classmethod
    def list_profiles(cls) -> list[dict]:
        return list(cls._profiles().values())

    @classmethod
    def get_profile(cls, profile_id: str) -> dict | None:
        return cls._profiles().get(profile_id)

    @classmethod
    def active_profile_id(cls) -> str:
        return cls.LLM_ACTIVE_PROFILE or f"{cls.LLM_PROVIDER}-default"

    @classmethod
    def _store_profiles(cls, profiles: dict) -> None:
        set_key(str(ENV_PATH), "LLM_PROFILES", json.dumps(profiles, ensure_ascii=False))

    @classmethod
    def save_profile(cls, *, profile_id: str = "", name: str, provider: str,
                     api_key: str, base_url: str, model: str, protocol: str) -> dict:
        from uuid import uuid4
        profiles = cls._profiles()
        existing = profiles.get(profile_id)
        if profile_id and not existing:
            raise ValueError("Profile not found")
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 80 or any(
                character in name for character in "\r\n"):
            raise ValueError("A profile name is required (maximum 80 characters)")
        if existing and existing["provider"] != provider:
            raise ValueError("Provider cannot change on an existing profile")
        effective_key = api_key or (existing or {}).get("api_key", "")
        cls._validate_provider_values(provider, effective_key, base_url, model, protocol)
        profile_id = profile_id or uuid4().hex
        profile = {"id": profile_id, "name": name.strip(), "provider": provider,
                   "api_key": effective_key, "base_url": base_url, "model": model,
                   "protocol": protocol}
        profiles[profile_id] = profile
        cls._store_profiles(profiles)
        if profile_id == cls.active_profile_id():
            cls.save_provider_settings(provider, effective_key, base_url, model, protocol)
        return profile

    @classmethod
    def activate_profile(cls, profile_id: str) -> dict:
        profile = cls.get_profile(profile_id)
        if not profile:
            raise ValueError("Profile not found")
        cls.save_provider_settings(profile["provider"], profile["api_key"],
                                   profile["base_url"], profile["model"], profile["protocol"])
        set_key(str(ENV_PATH), "LLM_ACTIVE_PROFILE", profile_id)
        cls.LLM_ACTIVE_PROFILE = profile_id
        return profile

    @classmethod
    def delete_profile(cls, profile_id: str) -> None:
        profiles = cls._profiles()
        if profile_id == cls.active_profile_id():
            raise ValueError("Switch to another profile before deleting this one")
        if profile_id not in profiles:
            raise ValueError("Profile not found")
        del profiles[profile_id]
        cls._store_profiles(profiles)

    @classmethod
    def get_provider_settings(cls, provider: str) -> dict:
        if provider == "openai":
            return {"api_key": cls.OPENAI_API_KEY, "base_url": cls.OPENAI_BASE_URL,
                    "model": cls.OPENAI_MODEL, "protocol": cls.LLM_PROTOCOL}
        if provider == "deepseek":
            return {"api_key": cls.DEEPSEEK_API_KEY, "base_url": cls.DEEPSEEK_BASE_URL,
                    "model": cls.DEEPSEEK_MODEL, "protocol": cls.LLM_PROTOCOL}
        raise ValueError("Unknown LLM provider")

    @staticmethod
    def _valid_model_id(model_id: str) -> bool:
        return (0 < len(model_id) <= 128 and
                all(char.isalnum() or char in "-_.:/" for char in model_id))

    @classmethod
    def save_provider_settings(cls, provider: str, api_key: str,
                               base_url: str, model: str, protocol: str) -> None:
        cls._validate_provider_values(provider, api_key or cls.get_provider_settings(provider)["api_key"],
                                      base_url, model, protocol)
        prefix = provider.upper()
        values = {f"{prefix}_BASE_URL": base_url, f"{prefix}_MODEL": model,
                  "LLM_PROVIDER": provider, "LLM_PROTOCOL": protocol}
        if api_key:
            values[f"{prefix}_API_KEY"] = api_key
        for key, value in values.items():
            set_key(str(ENV_PATH), key, value)
            setattr(cls, key, value)
        cls._active_model = model

    @classmethod
    def _validate_provider_values(cls, provider: str, api_key: str,
                                  base_url: str, model: str, protocol: str) -> None:
        if provider not in ("deepseek", "openai"):
            raise ValueError("Unknown LLM provider")
        if protocol != "chat_completions":
            raise ValueError("Only OpenAI-compatible chat completions are supported")
        if not cls._valid_model_id(model) or not base_url or any("\n" in value or "\r" in value
                                         for value in (api_key, base_url, model)):
            raise ValueError("A valid model ID and base URL are required")
        if not api_key:
            raise ValueError("An API key is required to activate this provider")
        from urllib.parse import urlsplit
        url = urlsplit(base_url)
        if (url.scheme != "https" and
                not (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1"))):
            raise ValueError("Base URL must use HTTPS (or HTTP on localhost)")
        if not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("Invalid base URL")

    @classmethod
    def get_available_models(cls) -> list[dict]:
        if cls.LLM_PROVIDER == "openai":
            return [{"id": cls.get_model(), "name": cls.get_model()}]
        models = list(cls.AVAILABLE_MODELS)
        if cls.get_model() not in {entry["id"] for entry in models}:
            models.append({"id": cls.get_model(), "name": cls.get_model()})
        return models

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
            cls._active_model = cls.get_provider_settings(cls.LLM_PROVIDER)["model"]
        return cls._active_model

    @classmethod
    def set_model(cls, model_id: str) -> bool:
        """Switch the active model at runtime."""
        valid_ids = [m["id"] for m in cls.AVAILABLE_MODELS]
        if cls._valid_model_id(model_id) and (model_id in valid_ids or
                              cls.LLM_PROVIDER == "openai" or
                              model_id == cls.DEEPSEEK_MODEL):
            key = f"{cls.LLM_PROVIDER.upper()}_MODEL"
            set_key(str(ENV_PATH), key, model_id)
            setattr(cls, key, model_id)
            cls._active_model = model_id
            raw = dotenv_values(ENV_PATH).get("LLM_PROFILES")
            if raw:
                profiles = json.loads(raw)
                if cls.active_profile_id() in profiles:
                    profiles[cls.active_profile_id()]["model"] = model_id
                    cls._store_profiles(profiles)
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
        if not cls.get_provider_settings(cls.LLM_PROVIDER)["api_key"]:
            print(f"[ERROR] {cls.LLM_PROVIDER.upper()}_API_KEY not set in LLMs/.env")
            return False
        return True

    @classmethod
    def display(cls):
        """Print the current configuration to stdout with secrets masked."""

        def mask(s: str) -> str:
            return s[:8] + "***" + s[-4:] if len(s) > 12 else "***"

        settings = cls.get_provider_settings(cls.LLM_PROVIDER)
        print(f"  Provider:   {cls.LLM_PROVIDER}")
        print(f"  Model:      {cls.get_model()}")
        print(f"  Base URL:   {settings['base_url']}")
        print(f"  API Key:    {mask(settings['api_key'])}")
        print(f"  Workspace:  {cls.WORKSPACE_ROOT}")
        print(f"  Max Tokens: {cls.MAX_TOKENS}")
        print(f"  Temperature:{cls.TEMPERATURE}")
        print(f"  Pushover:   {'✅ Configured' if cls.PUSHOVER_USER and cls.PUSHOVER_TOKEN else '❌ Not configured'}")
