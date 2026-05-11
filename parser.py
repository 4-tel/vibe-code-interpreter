"""
Parser odpowiedzi LLM-a.
Wyciąga sekcje [DETEKCJA], [PARSOWANIE], [WYKONANIE], [STDOUT],
[SYSTEM_COMMANDS], [MEMORY_UPDATE], [STATUS], [EXPLAIN] z odpowiedzi.
"""

import json
import re
from dataclasses import dataclass, field


SECTION_NAMES = [
    "DETEKCJA",
    "PARSOWANIE",
    "WYKONANIE",
    "STDOUT",
    "SYSTEM_COMMANDS",
    "MEMORY_UPDATE",
    "STATUS",
    "EXPLAIN",
]


@dataclass
class ParsedResponse:
    detekcja: str = ""
    parsowanie: str = ""
    wykonanie: str = ""
    stdout: str = ""
    system_commands: list[str] = field(default_factory=list)
    memory_update: dict | None = None
    status_exit_code: int = 0
    status_error: str = "none"
    explain: str = ""
    raw: str = ""
    parse_errors: list[str] = field(default_factory=list)


def _extract_section(text: str, section_name: str) -> str:
    """Wyciąga zawartość konkretnej sekcji z tekstu odpowiedzi LLM-a."""
    # Pattern: [SECTION_NAME]\n...content...\n[NEXT_SECTION] lub koniec
    other_sections = "|".join(s for s in SECTION_NAMES if s != section_name)
    pattern = rf"\[{section_name}\]\s*\n?(.*?)(?=\[(?:{other_sections})\]|\Z)"
    match = re.search(pattern, text, re.DOTALL)
    if not match:
        return ""
    return match.group(1).strip()


def _parse_status(status_text: str) -> tuple[int, str]:
    """Parsuje sekcję STATUS - exit_code i error."""
    exit_code = 0
    error = "none"

    exit_match = re.search(r"exit_code\s*:\s*(-?\d+)", status_text)
    if exit_match:
        try:
            exit_code = int(exit_match.group(1))
        except ValueError:
            pass

    error_match = re.search(r"error\s*:\s*(.+?)(?:\n|$)", status_text)
    if error_match:
        error = error_match.group(1).strip()

    return exit_code, error


def _parse_memory(memory_text: str) -> tuple[dict | None, str | None]:
    """Parsuje sekcję MEMORY_UPDATE jako JSON. Zwraca (memory, error)."""
    if not memory_text.strip():
        return None, "empty memory section"

    # LLM może opakować w ```json ... ``` mimo instrukcji
    cleaned = memory_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*\n?", "", cleaned)
    cleaned = re.sub(r"\n?```\s*$", "", cleaned)

    try:
        return json.loads(cleaned), None
    except json.JSONDecodeError as e:
        # Spróbuj wyłuskać największy JSON obiekt
        json_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group(0)), None
            except json.JSONDecodeError:
                pass
        return None, f"JSON decode error: {e}"


def _parse_commands(commands_text: str) -> list[str]:
    """Parsuje sekcję SYSTEM_COMMANDS - lista komend, jedna na linię."""
    if not commands_text.strip():
        return []

    commands = []
    for line in commands_text.split("\n"):
        line = line.strip()
        # Pomiń puste linie, komentarze, fragmenty bloków kodu
        if not line or line.startswith("#") or line.startswith("```"):
            continue
        commands.append(line)
    return commands


def parse_response(raw_response: str) -> ParsedResponse:
    """Parsuje pełną odpowiedź LLM-a."""
    result = ParsedResponse(raw=raw_response)

    result.detekcja = _extract_section(raw_response, "DETEKCJA")
    result.parsowanie = _extract_section(raw_response, "PARSOWANIE")
    result.wykonanie = _extract_section(raw_response, "WYKONANIE")
    result.stdout = _extract_section(raw_response, "STDOUT")
    result.explain = _extract_section(raw_response, "EXPLAIN")

    commands_text = _extract_section(raw_response, "SYSTEM_COMMANDS")
    result.system_commands = _parse_commands(commands_text)

    memory_text = _extract_section(raw_response, "MEMORY_UPDATE")
    memory, mem_err = _parse_memory(memory_text)
    result.memory_update = memory
    if mem_err:
        result.parse_errors.append(f"[MEMORY_UPDATE] {mem_err}")

    status_text = _extract_section(raw_response, "STATUS")
    if status_text:
        result.status_exit_code, result.status_error = _parse_status(status_text)
    else:
        result.parse_errors.append("[STATUS] missing section")

    # Walidacja podstawowa
    if not result.detekcja and not result.stdout and not result.system_commands:
        result.parse_errors.append("Response appears empty or malformed")

    return result
