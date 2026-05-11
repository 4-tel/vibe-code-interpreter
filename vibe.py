#!/usr/bin/env python3
"""
Vibe IDE - Universal Code Interpreter REPL.
Działa jak `python` w trybie interaktywnym, ale dla DOWOLNEGO języka -
LLM symuluje wykonanie.

Uruchomienie:
    python vibe.py                   # REPL z whitelistą + potwierdzeniami
    python vibe.py --full-access     # bez pytań o komendy systemowe
    python vibe.py plik.vibed        # wykonaj plik i wyjdź
    python vibe.py --config PATH     # użyj konkretnego configu
"""

import argparse
import json
import os
import readline  # noqa: F401 - włącza historię/edycję linii w input()
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from config_loader import (
    DEFAULT_CONFIG, GLOBAL_CONFIG_PATH, find_config_path,
    get_provider_config, load_config, save_config,
)
from executor import execute_commands
from llm_client import LLMClient, LLMError
from memory import MemoryManager
from parser import parse_response
from prompt import build_system_prompt


# --- ANSI colors ---
class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    GRAY = "\033[90m"


VIBED_EXT = ".vibed"
BANNER = f"""{C.MAGENTA}{C.BOLD}
 ╔══════════════════════════════════════════════╗
 ║   ✦  V I B E   I D E  ✦                      ║
 ║   Universal Code Interpreter                 ║
 ╚══════════════════════════════════════════════╝{C.RESET}
{C.GRAY}  Pisz w dowolnym języku. LLM zinterpretuje.
  Wpisz {C.RESET}{C.CYAN}:help{C.RESET}{C.GRAY} aby zobaczyć komendy IDE.{C.RESET}
"""


HELP_TEXT = f"""
{C.BOLD}Komendy IDE:{C.RESET}
  {C.CYAN}:help{C.RESET}                  ta pomoc
  {C.CYAN}:open <plik>{C.RESET}           wczytaj plik .vibed do bufora i pokaż
  {C.CYAN}:save <plik>{C.RESET}           zapisz ostatni kod do pliku .vibed
  {C.CYAN}:run <plik>{C.RESET}            wykonaj plik .vibed
  {C.CYAN}:edit{C.RESET}                  otwórz multi-line editor ($EDITOR / nano)
  {C.CYAN}:reset{C.RESET}                 wyczyść pamięć interpretera
  {C.CYAN}:inspect [zmienna]{C.RESET}     pokaż pamięć (lub konkretną zmienną)
  {C.CYAN}:trace{C.RESET}                 pokaż pełną ostatnią odpowiedź LLM-a
  {C.CYAN}:config{C.RESET}                pokaż aktualny config + ścieżkę
  {C.CYAN}:history{C.RESET}               historia uruchomień (ostatnie 20)
  {C.CYAN}:provider <name>{C.RESET}       przełącz providera (anthropic/openai/ollama/llamacpp)
  {C.CYAN}:exit{C.RESET} / {C.CYAN}:quit{C.RESET}          wyjście

{C.BOLD}Tryb wprowadzania kodu:{C.RESET}
  • Enter na końcu = wyślij
  • {C.YELLOW}\\{C.RESET} na końcu linii = kontynuacja (multi-line)
  • {C.CYAN}:edit{C.RESET} dla dłuższego kodu w edytorze

{C.BOLD}Tryby bezpieczeństwa:{C.RESET}
  • Domyślnie: każda komenda systemowa wymaga potwierdzenia y/N
  • {C.YELLOW}--full-access{C.RESET} przy starcie: bez pytań (poza oczywiście niebezpiecznymi)
"""


def print_banner():
    print(BANNER)


def print_error(msg: str):
    print(f"{C.RED}{C.BOLD}✗ {msg}{C.RESET}")


def print_warn(msg: str):
    print(f"{C.YELLOW}⚠  {msg}{C.RESET}")


def print_info(msg: str):
    print(f"{C.CYAN}{msg}{C.RESET}")


def print_dim(msg: str):
    print(f"{C.GRAY}{msg}{C.RESET}")


# --- Input handling ---

def read_user_input(prompt_str: str = f"{C.MAGENTA}{C.BOLD}vibe>{C.RESET} ") -> str | None:
    """
    Czyta input od usera, obsługując multi-line przez `\\` na końcu linii.
    Zwraca None przy EOF/Ctrl+D.
    """
    lines = []
    current_prompt = prompt_str
    while True:
        try:
            line = input(current_prompt)
        except EOFError:
            print()
            return None
        except KeyboardInterrupt:
            print(f"\n{C.GRAY}^C (use :exit to quit){C.RESET}")
            return ""

        if line.rstrip().endswith("\\"):
            # Multi-line continuation
            lines.append(line.rstrip()[:-1])
            current_prompt = f"{C.MAGENTA}{C.DIM}...  {C.RESET} "
        else:
            lines.append(line)
            break
    return "\n".join(lines)


def open_in_editor(initial_text: str = "") -> str | None:
    """Otwiera $EDITOR z zawartością, zwraca finalny tekst."""
    editor = os.environ.get("EDITOR", "nano")
    with tempfile.NamedTemporaryFile(
        mode="w+", suffix=VIBED_EXT, delete=False, encoding="utf-8"
    ) as tf:
        if initial_text:
            tf.write(initial_text)
        tmp_path = tf.name
    try:
        ret = subprocess.call([editor, tmp_path])
        if ret != 0:
            print_warn(f"Editor zakończony z kodem {ret}")
        with open(tmp_path, "r", encoding="utf-8") as f:
            return f.read()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


# --- Display helpers ---

def display_execution_result(parsed, exec_results: list, verbose: bool = False):
    """Pokazuje wynik wykonania użytkownikowi (domyślnie tylko STDOUT + ewentualne błędy)."""

    # 1. STDOUT z LLM-a
    if parsed.stdout:
        print(parsed.stdout)

    # 2. Output z komend systemowych
    for r in exec_results:
        if r.skipped_reason:
            print_warn(f"[skipped] {r.command}  →  {r.skipped_reason}")
            continue
        if r.stdout:
            print(r.stdout, end="" if r.stdout.endswith("\n") else "\n")
        if r.stderr:
            print(f"{C.RED}{r.stderr}{C.RESET}", end="" if r.stderr.endswith("\n") else "\n")
        if r.returncode != 0:
            print_dim(f"  (komenda zakończona z kodem {r.returncode})")

    # 3. Błędy ze STATUS od LLM-a
    if parsed.status_exit_code != 0:
        err = parsed.status_error if parsed.status_error and parsed.status_error != "none" else "unknown"
        print_error(f"interpreter error (exit {parsed.status_exit_code}): {err}")

    # 4. Errory parsowania
    if parsed.parse_errors:
        for e in parsed.parse_errors:
            print_dim(f"  [parse warning] {e}")

    # 5. Verbose: pokaż pełen ślad
    if verbose:
        print_dim("\n── [DETEKCJA] ──")
        print_dim(parsed.detekcja or "(brak)")
        print_dim("\n── [PARSOWANIE] ──")
        print_dim(parsed.parsowanie or "(brak)")
        print_dim("\n── [WYKONANIE] ──")
        print_dim(parsed.wykonanie or "(brak)")


# --- Core execution flow ---

def execute_code(
    code: str,
    *,
    llm: LLMClient,
    memory: MemoryManager,
    config: dict,
    full_access: bool,
    verbose: bool = False,
) -> None:
    """Wykonuje kod (wysyła do LLM-a, parsuje, odpala komendy, aktualizuje pamięć)."""
    if not code.strip():
        return

    # Krok 1: wczytaj aktualną pamięć i zbuduj prompt
    memory_state = memory.load_memory()
    system_prompt = build_system_prompt(memory_state)

    # Krok 2: wyślij do LLM-a
    print_dim(f"  ⋯ pytam {llm.provider}/{llm.model} …")
    t0 = time.time()
    try:
        raw_response = llm.chat(system_prompt, code, max_tokens=config.get("max_tokens", 4096))
    except LLMError as e:
        print_error(f"LLM error: {e}")
        return
    except Exception as e:
        print_error(f"Nieoczekiwany błąd LLM: {e}")
        return
    elapsed = time.time() - t0

    # Krok 3: parsuj odpowiedź
    parsed = parse_response(raw_response)

    # Krok 4: zakolejkuj zapis last_response i historii (watcher)
    memory.queue_last_response(raw_response)
    memory.queue_history_entry({
        "ts": time.time(),
        "code": code,
        "provider": llm.provider,
        "model": llm.model,
        "elapsed": elapsed,
        "exit_code": parsed.status_exit_code,
    })

    # Krok 5: wykonaj komendy systemowe
    exec_results = []
    if parsed.system_commands:
        whitelist = config.get("whitelist", [])
        auto_confirm = config.get("auto_confirm_safe", False)
        exec_results = execute_commands(
            parsed.system_commands,
            whitelist=whitelist,
            full_access=full_access,
            auto_confirm_safe=auto_confirm,
        )

    # Krok 6: aktualizuj pamięć (jeśli LLM zwrócił [MEMORY_UPDATE])
    if parsed.memory_update is not None:
        memory.queue_memory_update(parsed.memory_update)
    else:
        # Brak update'u - zachowaj poprzedni stan, ostrzeż w verbose
        if verbose:
            print_warn("LLM nie zwrócił sekcji [MEMORY_UPDATE] - zachowuję poprzedni stan.")

    # Krok 7: pokaż wynik
    display_execution_result(parsed, exec_results, verbose=verbose)


# --- IDE commands (:foo) ---

class REPLState:
    def __init__(self):
        self.last_code: str = ""
        self.verbose_next: bool = False


def handle_ide_command(
    cmd: str,
    state: REPLState,
    *,
    llm_holder: dict,
    memory: MemoryManager,
    config_holder: dict,
    config_path: Path,
    full_access: bool,
) -> bool:
    """
    Obsługuje komendę :foo.
    Zwraca True jeśli REPL ma kontynuować, False jeśli wyjść.
    `llm_holder` i `config_holder` są opakowaniami żeby móc swapnąć providera w locie.
    """
    parts = cmd.strip().split(maxsplit=1)
    head = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    config = config_holder["config"]

    if head in (":exit", ":quit", ":q"):
        return False

    if head == ":help":
        print(HELP_TEXT)
        return True

    if head == ":reset":
        memory.reset()
        print_info("✓ pamięć interpretera wyczyszczona")
        return True

    if head == ":inspect":
        memory.flush()
        state_data = memory.load_memory()
        if arg:
            if arg in state_data.get("variables", {}):
                print(json.dumps(state_data["variables"][arg], indent=2, ensure_ascii=False))
            elif arg in state_data.get("functions", {}):
                print(state_data["functions"][arg])
            elif arg in state_data.get("classes", {}):
                print(state_data["classes"][arg])
            else:
                print_warn(f"'{arg}' nie znalezione w pamięci")
        else:
            print(json.dumps(state_data, indent=2, ensure_ascii=False))
        return True

    if head == ":trace":
        memory.flush()
        last = memory.load_last_response()
        if not last:
            print_warn("brak poprzedniej odpowiedzi do pokazania")
        else:
            print(last)
        return True

    if head == ":config":
        print(f"{C.DIM}Config loaded from:{C.RESET} {config_path}")
        print(json.dumps(config, indent=2, ensure_ascii=False))
        return True

    if head == ":history":
        memory.flush()
        hist_file = memory.history_file
        if not hist_file.exists():
            print_warn("brak historii")
            return True
        with open(hist_file, "r", encoding="utf-8") as f:
            entries = [json.loads(line) for line in f if line.strip()]
        for e in entries[-20:]:
            ts = time.strftime("%H:%M:%S", time.localtime(e.get("ts", 0)))
            rc = e.get("exit_code", "?")
            code_preview = e.get("code", "")[:60].replace("\n", "↵ ")
            color = C.GREEN if rc == 0 else C.RED
            print(f"{C.GRAY}{ts}{C.RESET}  {color}rc={rc}{C.RESET}  {code_preview}")
        return True

    if head == ":provider":
        if not arg:
            print_info(f"aktywny: {config['active_provider']}")
            print_dim(f"dostępne: {', '.join(config['providers'].keys())}")
            return True
        if arg not in config["providers"]:
            print_error(f"Nieznany provider: {arg}")
            return True
        config["active_provider"] = arg
        try:
            name, prov_cfg = get_provider_config(config)
            llm_holder["llm"] = LLMClient(name, prov_cfg)
            print_info(f"✓ przełączono na: {name} ({prov_cfg.get('model')})")
        except Exception as e:
            print_error(f"Błąd przełączenia: {e}")
        return True

    if head == ":open":
        if not arg:
            print_error("użycie: :open <plik.vibed>")
            return True
        path = Path(arg)
        if not path.exists():
            print_error(f"plik nie istnieje: {path}")
            return True
        content = path.read_text(encoding="utf-8")
        state.last_code = content
        print_dim(f"── {path} ──")
        print(content)
        print_dim("─" * 40)
        print_info("plik wczytany do bufora (użyj :run aby wykonać)")
        return True

    if head == ":save":
        if not arg:
            print_error("użycie: :save <plik.vibed>")
            return True
        path = Path(arg)
        if path.suffix != VIBED_EXT:
            path = path.with_suffix(VIBED_EXT)
        if not state.last_code:
            print_warn("brak kodu do zapisania (wykonaj coś najpierw)")
            return True
        path.write_text(state.last_code, encoding="utf-8")
        print_info(f"✓ zapisano: {path}")
        return True

    if head == ":run":
        if not arg:
            # Wykonaj bufor
            if not state.last_code:
                print_error("brak kodu w buforze (użyj :open najpierw)")
                return True
            execute_code(
                state.last_code,
                llm=llm_holder["llm"], memory=memory, config=config,
                full_access=full_access,
            )
            return True
        path = Path(arg)
        if not path.exists():
            print_error(f"plik nie istnieje: {path}")
            return True
        content = path.read_text(encoding="utf-8")
        state.last_code = content
        print_dim(f"── wykonuję {path} ──")
        execute_code(
            content,
            llm=llm_holder["llm"], memory=memory, config=config,
            full_access=full_access,
        )
        return True

    if head == ":edit":
        content = open_in_editor(state.last_code)
        if content is None or not content.strip():
            print_dim("(pusty edit, nic nie wykonuję)")
            return True
        state.last_code = content
        execute_code(
            content,
            llm=llm_holder["llm"], memory=memory, config=config,
            full_access=full_access,
        )
        return True

    if head == ":verbose":
        state.verbose_next = True
        print_dim("następne uruchomienie z verbose (pełny ślad)")
        return True

    print_error(f"nieznana komenda: {head}  (wpisz :help)")
    return True


# --- Main entry ---

def main():
    parser = argparse.ArgumentParser(
        description="Vibe IDE - Universal Code Interpreter",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Pisz w dowolnym języku - LLM zinterpretuje."
    )
    parser.add_argument("file", nargs="?", help="plik .vibed do wykonania (zamiast REPL)")
    parser.add_argument("--full-access", action="store_true",
                        help="bez pytań o komendy systemowe (uważaj!)")
    parser.add_argument("--config", type=Path, default=None,
                        help="ścieżka do config.json (domyślnie: ./config.json lub ~/.vibe/config.json)")
    parser.add_argument("--provider", default=None,
                        help="wymuś providera (anthropic/openai/ollama/llamacpp)")
    parser.add_argument("--init-config", action="store_true",
                        help="utwórz domyślny config w ~/.vibe/config.json i zakończ")
    args = parser.parse_args()

    if args.init_config:
        from config_loader import ensure_global_config
        path = ensure_global_config()
        print(f"✓ config utworzony w: {path}")
        print("Edytuj go i dodaj swój api_key.")
        return 0

    # Załaduj config
    try:
        config, config_path = load_config(args.config)
    except Exception as e:
        print_error(f"Błąd ładowania configu: {e}")
        return 1

    # Provider
    try:
        provider_name, provider_cfg = get_provider_config(config, args.provider)
        if not provider_cfg.get("api_key") and provider_name in ("anthropic", "openai"):
            print_error(f"Brak api_key dla '{provider_name}'. Edytuj {config_path}")
            return 1
        llm = LLMClient(provider_name, provider_cfg)
    except Exception as e:
        print_error(f"Błąd inicjalizacji LLM: {e}")
        return 1

    # Memory + watcher
    memory = MemoryManager(Path.cwd())
    memory.start_watcher()

    full_access = args.full_access or config.get("full_access", False)

    try:
        # Tryb file: wykonaj i wyjdź
        if args.file:
            path = Path(args.file)
            if not path.exists():
                print_error(f"plik nie istnieje: {path}")
                return 1
            content = path.read_text(encoding="utf-8")
            print_dim(f"── wykonuję {path} (provider: {provider_name}) ──")
            execute_code(content, llm=llm, memory=memory, config=config, full_access=full_access)
            memory.flush()
            return 0

        # Tryb REPL
        print_banner()
        print(f"{C.DIM}provider:{C.RESET} {provider_name} / {provider_cfg.get('model')}    "
              f"{C.DIM}config:{C.RESET} {config_path}    "
              f"{C.DIM}full_access:{C.RESET} {full_access}")
        print()

        state = REPLState()
        llm_holder = {"llm": llm}
        config_holder = {"config": config}

        while True:
            user_in = read_user_input()
            if user_in is None:  # EOF
                break
            if user_in == "":
                continue

            # Komenda IDE?
            if user_in.lstrip().startswith(":"):
                cont = handle_ide_command(
                    user_in.lstrip(),
                    state,
                    llm_holder=llm_holder, memory=memory,
                    config_holder=config_holder, config_path=config_path,
                    full_access=full_access,
                )
                if not cont:
                    break
                continue

            # Normalny kod do wykonania
            state.last_code = user_in
            verbose = state.verbose_next
            state.verbose_next = False
            execute_code(
                user_in,
                llm=llm_holder["llm"], memory=memory, config=config,
                full_access=full_access, verbose=verbose,
            )

        print(f"\n{C.GRAY}bye.{C.RESET}")
        return 0
    finally:
        memory.flush()
        memory.stop_watcher()


if __name__ == "__main__":
    sys.exit(main())
