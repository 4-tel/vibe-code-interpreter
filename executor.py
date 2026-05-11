"""
Wykonywanie poleceń systemowych z whitelistą + interaktywnym potwierdzeniem.
Tryb --full-access pomija pytania.
"""

import shlex
import subprocess
from dataclasses import dataclass


DEFAULT_WHITELIST = [
    "ls", "pwd", "cd", "cat", "head", "tail", "echo", "mkdir", "touch",
    "cp", "mv", "grep", "find", "wc", "sort", "uniq", "tree",
    "python", "python3", "pip", "pip3",
    "node", "npm", "git", "curl", "wget", "which", "whoami", "date", "env",
]


@dataclass
class CommandResult:
    command: str
    executed: bool
    skipped_reason: str = ""
    stdout: str = ""
    stderr: str = ""
    returncode: int = 0


def get_base_command(command: str) -> str:
    """Wyciąga główną komendę (pierwsze słowo po pipach/podejrzanych operatorach)."""
    try:
        parts = shlex.split(command)
    except ValueError:
        # Niepoprawny shell quoting - traktuj jako podejrzane
        parts = command.split()
    if not parts:
        return ""
    base = parts[0]
    # Wytnij ścieżkę: /usr/bin/python -> python
    if "/" in base:
        base = base.rsplit("/", 1)[-1]
    return base


def is_whitelisted(command: str, whitelist: list[str]) -> bool:
    """Sprawdza czy główna komenda jest na whitelistcie."""
    base = get_base_command(command)
    return base in whitelist


def _looks_suspicious(command: str) -> str | None:
    """Heurystyki dla oczywiście niebezpiecznych komend. Zwraca powód lub None."""
    lowered = command.lower()
    danger_patterns = [
        ("rm -rf /", "rekursywne usuwanie z roota"),
        ("rm -rf /*", "rekursywne usuwanie z roota"),
        (":(){:|:&};:", "fork bomb"),
        ("mkfs", "formatowanie dysku"),
        ("dd if=", "operacja dd - potencjalnie destrukcyjna"),
        ("> /dev/sd", "zapis do urządzenia blokowego"),
        ("chmod -r 777 /", "rekursywna zmiana uprawnień roota"),
    ]
    for pattern, reason in danger_patterns:
        if pattern in lowered:
            return reason
    return None


def ask_confirmation(command: str, reason: str = "") -> bool:
    """Pyta usera o zgodę. Zwraca True jeśli y/yes."""
    prefix = f"⚠  {reason}\n" if reason else ""
    prompt = f"{prefix}Wykonać komendę: \033[1;33m{command}\033[0m ? [y/N]: "
    try:
        answer = input(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer in ("y", "yes", "tak", "t")


def run_command(command: str, timeout: int = 60) -> tuple[str, str, int]:
    """Faktycznie wykonuje komendę przez subprocess. Zwraca (stdout, stderr, rc)."""
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.stdout, result.stderr, result.returncode
    except subprocess.TimeoutExpired:
        return "", f"Command timed out after {timeout}s", 124
    except Exception as e:
        return "", f"Execution error: {e}", 1


def execute_commands(
    commands: list[str],
    whitelist: list[str],
    full_access: bool = False,
    auto_confirm_safe: bool = False,
) -> list[CommandResult]:
    """
    Wykonuje listę komend zgodnie z polityką bezpieczeństwa.

    - full_access=True: wszystko bez pytania (oprócz oczywiście niebezpiecznych - tam i tak pytamy)
    - whitelist + auto_confirm_safe=True: komendy z whitelisty bez pytania
    - whitelist + auto_confirm_safe=False: pytanie y/N nawet dla whitelisty
    - poza whitelistą i bez full_access: blok
    """
    results = []

    for cmd in commands:
        if not cmd.strip():
            continue

        suspicious = _looks_suspicious(cmd)

        # Komendy oczywiście niebezpieczne - zawsze pytamy, niezależnie od trybu
        if suspicious:
            if not ask_confirmation(cmd, reason=f"NIEBEZPIECZNE: {suspicious}"):
                results.append(CommandResult(cmd, False, skipped_reason=f"odrzucone (niebezpieczne: {suspicious})"))
                continue
            stdout, stderr, rc = run_command(cmd)
            results.append(CommandResult(cmd, True, stdout=stdout, stderr=stderr, returncode=rc))
            continue

        whitelisted = is_whitelisted(cmd, whitelist)

        if full_access:
            # Tryb pełnego zaufania - lecimy bez pytania
            stdout, stderr, rc = run_command(cmd)
            results.append(CommandResult(cmd, True, stdout=stdout, stderr=stderr, returncode=rc))
            continue

        if not whitelisted:
            # Spoza whitelisty bez full_access - pytamy zawsze
            base = get_base_command(cmd)
            if not ask_confirmation(cmd, reason=f"komenda '{base}' SPOZA whitelisty"):
                results.append(CommandResult(cmd, False, skipped_reason="odrzucone (spoza whitelisty)"))
                continue
            stdout, stderr, rc = run_command(cmd)
            results.append(CommandResult(cmd, True, stdout=stdout, stderr=stderr, returncode=rc))
            continue

        # Z whitelisty
        if auto_confirm_safe:
            stdout, stderr, rc = run_command(cmd)
            results.append(CommandResult(cmd, True, stdout=stdout, stderr=stderr, returncode=rc))
        else:
            if not ask_confirmation(cmd):
                results.append(CommandResult(cmd, False, skipped_reason="odrzucone przez użytkownika"))
                continue
            stdout, stderr, rc = run_command(cmd)
            results.append(CommandResult(cmd, True, stdout=stdout, stderr=stderr, returncode=rc))

    return results
