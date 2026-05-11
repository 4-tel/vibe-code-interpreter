"""
Zarządzanie pamięcią interpretera.
Każdy projekt ma własny folder .vibe_memory/ (per-katalog roboczy),
podobnie jak Python tworzy __pycache__.

Watcher: osobny wątek monitoruje kolejkę aktualizacji pamięci
i zapisuje atomowo do pliku.
"""

import json
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any


MEMORY_DIR_NAME = ".vibe_memory"
MEMORY_FILE_NAME = "state.json"
HISTORY_FILE_NAME = "history.jsonl"
LAST_RESPONSE_FILE = "last_response.txt"


class MemoryManager:
    """Zarządza stanem pamięci interpretera per-projekt."""

    def __init__(self, project_dir: Path | str | None = None):
        self.project_dir = Path(project_dir) if project_dir else Path.cwd()
        self.memory_dir = self.project_dir / MEMORY_DIR_NAME
        self.memory_file = self.memory_dir / MEMORY_FILE_NAME
        self.history_file = self.memory_dir / HISTORY_FILE_NAME
        self.last_response_file = self.memory_dir / LAST_RESPONSE_FILE
        self.memory_dir.mkdir(exist_ok=True)

        # Watcher infrastructure
        self._update_queue: queue.Queue = queue.Queue()
        self._stop_event = threading.Event()
        self._watcher_thread: threading.Thread | None = None
        # RLock bo niektóre metody zagnieżdżają lock (np. reset -> _write_memory_atomic)
        self._lock = threading.RLock()

    # --- Watcher lifecycle ---

    def start_watcher(self) -> None:
        """Uruchamia wątek-watcher zapisujący aktualizacje pamięci."""
        if self._watcher_thread and self._watcher_thread.is_alive():
            return
        self._stop_event.clear()
        self._watcher_thread = threading.Thread(
            target=self._watcher_loop, daemon=True, name="vibe-memory-watcher"
        )
        self._watcher_thread.start()

    def stop_watcher(self) -> None:
        """Zatrzymuje watchera (czeka na flush)."""
        self._stop_event.set()
        # Sentinel żeby wyrwać get() z blokowania
        self._update_queue.put(None)
        if self._watcher_thread:
            self._watcher_thread.join(timeout=2.0)

    def _watcher_loop(self) -> None:
        """Pętla watchera - czeka na aktualizacje i zapisuje atomowo."""
        while not self._stop_event.is_set():
            try:
                item = self._update_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:  # sentinel
                break
            kind, payload = item
            try:
                if kind == "memory":
                    self._write_memory_atomic(payload)
                elif kind == "history":
                    self._append_history(payload)
                elif kind == "last_response":
                    self._write_last_response(payload)
            except Exception as e:
                # Watcher musi przeżyć błędy IO
                print(f"\n[watcher error] {e}")

    # --- Public API ---

    def queue_memory_update(self, memory_state: dict) -> None:
        """Kolejkuje aktualizację stanu pamięci (watcher zapisze asynchronicznie)."""
        self._update_queue.put(("memory", memory_state))

    def queue_history_entry(self, entry: dict) -> None:
        """Kolejkuje wpis historii."""
        self._update_queue.put(("history", entry))

    def queue_last_response(self, raw: str) -> None:
        """Kolejkuje zapis ostatniej surowej odpowiedzi LLM-a (dla :trace)."""
        self._update_queue.put(("last_response", raw))

    def load_memory(self) -> dict:
        """Wczytuje aktualny stan pamięci z pliku."""
        with self._lock:
            if not self.memory_file.exists():
                return self._empty_state()
            try:
                with open(self.memory_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                # Upewnij się że wszystkie klucze istnieją
                empty = self._empty_state()
                empty.update(data)
                return empty
            except (json.JSONDecodeError, OSError):
                return self._empty_state()

    def load_last_response(self) -> str:
        """Wczytuje ostatnią surową odpowiedź LLM-a."""
        if not self.last_response_file.exists():
            return ""
        try:
            return self.last_response_file.read_text(encoding="utf-8")
        except OSError:
            return ""

    def reset(self) -> None:
        """Czyści pamięć (zostawiając pliki w czystym stanie)."""
        with self._lock:
            self._write_memory_atomic(self._empty_state())

    def flush(self, timeout: float = 2.0) -> None:
        """Czeka aż kolejka się opróżni (przed wyświetleniem stanu itd.)."""
        deadline = time.time() + timeout
        while not self._update_queue.empty() and time.time() < deadline:
            time.sleep(0.05)

    # --- Internal IO (musi być wywoływane spod _lock lub z watchera) ---

    @staticmethod
    def _empty_state() -> dict:
        return {
            "variables": {},
            "functions": {},
            "classes": {},
            "imports": [],
            "notes": "",
        }

    def _write_memory_atomic(self, state: dict) -> None:
        """Atomowy zapis: do tmp, potem rename."""
        with self._lock:
            tmp = self.memory_file.with_suffix(".json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2, ensure_ascii=False)
            os.replace(tmp, self.memory_file)

    def _append_history(self, entry: dict) -> None:
        with self._lock:
            with open(self.history_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _write_last_response(self, raw: str) -> None:
        with self._lock:
            self.last_response_file.write_text(raw, encoding="utf-8")
