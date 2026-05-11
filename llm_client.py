"""
Klient LLM - obsługuje wielu providerów przez unified interface.
Używa tylko `requests` + `json` żeby unikać dużych SDK.
"""

import json
from typing import Any

try:
    import requests
except ImportError:
    requests = None  # type: ignore


class LLMError(Exception):
    pass


class LLMClient:
    """Uniwersalny klient LLM."""

    def __init__(self, provider: str, config: dict):
        if requests is None:
            raise LLMError("Pakiet 'requests' nie jest zainstalowany. Zrób: pip install requests")
        self.provider = provider
        self.config = config
        self.model = config.get("model")
        self.api_key = config.get("api_key")
        self.base_url = config.get("base_url")

    def chat(self, system_prompt: str, user_message: str, max_tokens: int = 4096) -> str:
        """Wysyła zapytanie do LLM-a i zwraca pełną odpowiedź jako string."""
        if self.provider == "anthropic":
            return self._anthropic(system_prompt, user_message, max_tokens)
        elif self.provider == "gemini":
            return self._openai_compatible(
                system_prompt, user_message, max_tokens,
                base_url=self.base_url or "https://generativelanguage.googleapis.com/v1",
                api_key=self.api_key,
            )
        elif self.provider == "openai":
            return self._openai_compatible(
                system_prompt, user_message, max_tokens,
                base_url=self.base_url or "https://api.openai.com/v1",
                api_key=self.api_key,
            )
        elif self.provider == "ollama":
            return self._ollama(system_prompt, user_message, max_tokens)
        elif self.provider == "llamacpp":
            # llama.cpp / LM Studio / itd. - OpenAI-compatible
            return self._openai_compatible(
                system_prompt, user_message, max_tokens,
                base_url=self.base_url or "http://localhost:8080/v1",
                api_key=self.api_key or "no-key",
            )
        else:
            raise LLMError(f"Nieznany provider: {self.provider}")

    # --- Anthropic ---

    def _anthropic(self, system_prompt: str, user_message: str, max_tokens: int) -> str:
        if not self.api_key:
            raise LLMError("Brak api_key dla providera 'anthropic'")
        url = (self.base_url or "https://api.anthropic.com") + "/v1/messages"
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": self.model or "claude-opus-4-7",
            "max_tokens": max_tokens,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_message}],
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=120)
        if resp.status_code != 200:
            raise LLMError(f"Anthropic API error {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        # data.content to lista bloków
        parts = []
        for block in data.get("content", []):
            if block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts)

    # --- OpenAI / llama.cpp / LM Studio (OpenAI-compatible) ---

    def _openai_compatible(
        self,
        system_prompt: str,
        user_message: str,
        max_tokens: int,
        base_url: str,
        api_key: str | None,
    ) -> str:
        url = base_url.rstrip("/") + "/chat/completions"
        headers = {"content-type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": self.model or "gpt-4o",
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=180)
        if resp.status_code != 200:
            raise LLMError(f"API error {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as e:
            raise LLMError(f"Nieoczekiwany format odpowiedzi: {e}; {data}")

    # --- Ollama (natywne API) ---

    def _ollama(self, system_prompt: str, user_message: str, max_tokens: int) -> str:
        base = self.base_url or "http://localhost:11434"
        url = base.rstrip("/") + "/api/chat"
        payload = {
            "model": self.model or "llama3.1",
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "options": {"num_predict": max_tokens},
        }
        resp = requests.post(url, json=payload, timeout=300)
        if resp.status_code != 200:
            raise LLMError(f"Ollama API error {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        # Ollama zwraca {"message": {"content": "..."}}
        try:
            return data["message"]["content"]
        except KeyError as e:
            raise LLMError(f"Nieoczekiwany format odpowiedzi Ollama: {e}; {data}")
