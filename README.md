# ✦ Vibe IDE ✦

**Universal Code Interpreter** - REPL i IDE, w którym piszesz kod w *dowolnym* języku
(Python, polski, pseudokod, emoji, wymyślona przez ciebie składnia), a LLM go interpretuje.

```
 ╔══════════════════════════════════════════════╗
 ║   ✦  V I B E   I D E  ✦                      ║
 ║   Universal Code Interpreter                 ║
 ╚══════════════════════════════════════════════╝
```

## Co to jest?

Vibe IDE wysyła twój kod do LLM-a (Claude / GPT / Ollama / llama.cpp), który zachowuje się
jak interpreter Pythona - tyle że dla *dowolnego* języka. Stan (zmienne, funkcje, klasy)
jest utrzymywany między uruchomieniami w `.vibe_memory/state.json`, więc działa to jak
prawdziwy REPL.

Kiedy kod wymaga operacji systemowych (zapis pliku, instalacja paczki, uruchomienie
procesu), LLM zwraca komendy bash, które Vibe IDE wykonuje - z whitelistą i pytaniem
o potwierdzenie, dla bezpieczeństwa.

## Instalacja

```bash
git clone <repo>
cd vibe-ide
./install.sh
```

Następnie edytuj `~/.vibe/config.json` i wpisz swój klucz API:

```json
{
  "active_provider": "anthropic",
  "providers": {
    "anthropic": { "api_key": "sk-ant-...", "model": "claude-opus-4-7" }
  }
}
```

## Użycie

```bash
./vibe                              # REPL
./vibe --full-access                # bez pytań o komendy systemowe
./vibe examples/polski.vibed        # wykonaj plik i wyjdź
./vibe --provider ollama            # użyj lokalnego modelu
```

### Komendy w REPL

| Komenda | Opis |
|---|---|
| `:help` | pomoc |
| `:open <plik.vibed>` | wczytaj plik do bufora |
| `:save <plik.vibed>` | zapisz ostatni kod |
| `:run [plik]` | wykonaj plik lub bufor |
| `:edit` | otwórz `$EDITOR` (multi-line) |
| `:reset` | wyczyść pamięć interpretera |
| `:inspect [zmienna]` | pokaż stan pamięci |
| `:trace` | pełna ostatnia odpowiedź LLM-a |
| `:verbose` | następne wykonanie z pełnym śladem |
| `:provider <name>` | przełącz LLM-a w locie |
| `:config` | pokaż config |
| `:history` | historia uruchomień |
| `:exit` | wyjście |

### Multi-line w REPL

Linia kończąca się `\` kontynuuje wejście:

```
vibe> for i in range(5): \
...    print(i)
```

Albo wpisz `:edit` żeby otworzyć edytor.

## Przykład sesji

```
vibe> x = 42
vibe> y = "hello"
vibe> wypisz x razy 2 i y wielkimi literami
84
HELLO
vibe> :inspect
{
  "variables": {
    "x": { "value": 42, "type": "int" },
    "y": { "value": "hello", "type": "str" }
  },
  ...
}
vibe> stwórz plik test.txt z zawartością y
⚠  Wykonać komendę: echo "hello" > test.txt ? [y/N]: y
```

## Architektura

```
vibe-ide/
├── vibe.py            # główny CLI/REPL
├── prompt.py          # system prompt UCI
├── parser.py          # parser sekcji odpowiedzi LLM-a
├── executor.py        # wykonywanie komend + whitelist
├── memory.py          # zarządzanie stanem + watcher (wątek)
├── llm_client.py      # providery LLM-ów
├── config_loader.py   # config.json
└── examples/          # przykładowe .vibed
```

### Protokół odpowiedzi LLM-a

LLM zwraca odpowiedź w 7 sekcjach:

```
[DETEKCJA]       język + pewność
[PARSOWANIE]     konstrukcje + założenia
[WYKONANIE]      symulacja krok po kroku
[STDOUT]         to co user widzi
[SYSTEM_COMMANDS] komendy bash do wykonania
[MEMORY_UPDATE]  pełny stan pamięci jako JSON
[STATUS]         exit_code, error
```

Domyślnie user widzi tylko `[STDOUT]` + wynik komend systemowych + ewentualne błędy.
Użyj `:verbose` lub `:trace` dla pełnego śladu.

### Pamięć

Folder `.vibe_memory/` w bieżącym katalogu (jak `__pycache__`):

```
.vibe_memory/
├── state.json          # aktualny stan zmiennych/funkcji
├── history.jsonl       # historia uruchomień
└── last_response.txt   # surowa ostatnia odpowiedź LLM-a
```

Watcher (osobny wątek) zapisuje aktualizacje atomowo (przez `tmp` + `rename`).

## Bezpieczeństwo

Komendy systemowe są klasyfikowane:

1. **Niebezpieczne** (`rm -rf /`, `mkfs`, fork bomb, ...) - **zawsze** pytanie o potwierdzenie,
   nawet w `--full-access`.
2. **Spoza whitelisty** - pytanie y/N (chyba że `--full-access`).
3. **Z whitelisty** - pytanie y/N, chyba że `auto_confirm_safe: true` w configu lub `--full-access`.

Whitelistę edytuj w `config.json`.

## Providerzy

| Provider | Wymaga | base_url (default) |
|---|---|---|
| `anthropic` | api_key | `https://api.anthropic.com` |
| `openai` | api_key | `https://api.openai.com/v1` |
| `ollama` | - | `http://localhost:11434` |
| `llamacpp` | - | `http://localhost:8080/v1` (LM Studio, llama.cpp itp.) |

## Filozofia

To nie jest "AI coding assistant". To jest **interpreter** - LLM ma symulować wykonanie
twojego kodu *tak jakby* to był prawdziwy język. Działa, bo:

- Stan jest utrzymywany w plikach (nie polega na kontekście rozmowy)
- Output jest strukturalny (sekcje [STDOUT], [SYSTEM_COMMANDS], [MEMORY_UPDATE])
- IDE robi resztę: parsuje, odpala komendy, pamięta zmienne

W praktyce: możesz pisać Pythona, polski pseudokod, mieszać języki, wymyślać operatory -
LLM rozszyfruje i wykona.
