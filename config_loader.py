"""
Ładowanie i zapisywanie konfiguracji.
Lokalizacja: lokalna ./config.json (w katalogu projektu)
ALBO globalna ~/.vibe/config.json
Priorytet: lokalna > globalna.
"""

import json
import os
from pathlib import Path


GLOBAL_CONFIG_PATH = Path.home() / ".vibe" / "config.json"
LOCAL_CONFIG_NAME = "config.json"


DEFAULT_CONFIG = {
    "active_provider": "ollama",
    "providers": {
        "anthropic": {
            "api_key": "",
            "model": "claude-opus-4-7",
            "base_url": None
        },
        "openai": {
            "api_key": "",
            "model": "gpt-4o",
            "base_url": None
        },
        "ollama": {
            "api_key": None,
            "model": "codellama:13b",
            "base_url": "http://localhost:11434"
        },
        "llamacpp": {
            "api_key": None,
            "model": "local",
            "base_url": "http://localhost:8080/v1"
        }
    },
    "whitelist": [
        "ls", "pwd", "cd", "cat", "head", "tail", "echo", "mkdir", "touch",
        "cp", "mv", "grep", "find", "wc", "sort", "uniq", "tree",
        "python", "python3", "pip", "pip3",
        "node", "npm", "git", "curl", "wget", "which", "whoami", "date", "env"
    ],
    "full_access": False,
    "auto_confirm_safe": False,
    "max_tokens": 4096
}


def find_config_path() -> Path | None:
    """Szuka configu: najpierw lokalnie, potem globalnie."""
    local = Path.cwd() / LOCAL_CONFIG_NAME
    if local.exists():
        return local
    if GLOBAL_CONFIG_PATH.exists():
        return GLOBAL_CONFIG_PATH
    return None


def ensure_global_config() -> Path:
    """Tworzy domyślny config globalny jeśli nie istnieje."""
    GLOBAL_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not GLOBAL_CONFIG_PATH.exists():
        with open(GLOBAL_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2, ensure_ascii=False)
    return GLOBAL_CONFIG_PATH


def load_config(explicit_path: Path | None = None) -> tuple[dict, Path]:
    """Ładuje config. Zwraca (config, ścieżka_z_której_załadowano)."""
    path = explicit_path or find_config_path()
    if path is None:
        # Pierwszy run - utwórz globalny i powiedz userowi
        path = ensure_global_config()

    with open(path, "r", encoding="utf-8") as f:
        try:
            user_config = json.load(f)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Błąd parsowania configu {path}: {e}")

    # Deep merge z defaultem żeby nowe pola działały
    merged = _deep_merge(DEFAULT_CONFIG, user_config)
    return merged, path


def save_config(config: dict, path: Path) -> None:
    """Zapisuje config do podanej ścieżki."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def _deep_merge(base: dict, override: dict) -> dict:
    """Łączy słowniki rekursywnie - override nadpisuje base."""
    result = dict(base)
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def get_provider_config(config: dict, provider: str | None = None) -> tuple[str, dict]:
    """Zwraca (nazwa_providera, jego_config)."""
    name = provider or config.get("active_provider", "anthropic")
    providers = config.get("providers", {})
    if name not in providers:
        raise RuntimeError(f"Provider '{name}' nie jest skonfigurowany w config.json")
    return name, providers[name]
