#!/usr/bin/env bash
# Installer dla Vibe IDE.
# Tworzy venv, instaluje requirements, ustawia config globalny, dodaje skrót `vibe`.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"

GREEN='\033[0;32m'
YELLOW='\033[0;33m'
CYAN='\033[0;36m'
NC='\033[0m'

echo -e "${CYAN}── Vibe IDE installer ──${NC}"

# 1. venv
if [ ! -d "$VENV_DIR" ]; then
    echo -e "${YELLOW}→ tworzę venv w $VENV_DIR${NC}"
    python3 -m venv "$VENV_DIR"
fi

# 2. install deps
echo -e "${YELLOW}→ instaluję zależności${NC}"
"$VENV_DIR/bin/pip" install -q --upgrade pip
"$VENV_DIR/bin/pip" install -q -r "$SCRIPT_DIR/requirements.txt"

# 3. init global config
echo -e "${YELLOW}→ inicjuję config globalny${NC}"
"$VENV_DIR/bin/python" "$SCRIPT_DIR/vibe.py" --init-config || true

# 4. launcher
LAUNCHER="$SCRIPT_DIR/vibe"
cat > "$LAUNCHER" <<EOF
#!/usr/bin/env bash
exec "$VENV_DIR/bin/python" "$SCRIPT_DIR/vibe.py" "\$@"
EOF
chmod +x "$LAUNCHER"

echo
echo -e "${GREEN}✓ Gotowe!${NC}"
echo
echo "Uruchom:"
echo "  ${CYAN}$LAUNCHER${NC}                  # REPL"
echo "  ${CYAN}$LAUNCHER --full-access${NC}   # bez pytań"
echo "  ${CYAN}$LAUNCHER examples/hello.vibed${NC}"
echo
echo "Skonfiguruj klucz API:"
echo "  ${YELLOW}\$EDITOR ~/.vibe/config.json${NC}"
echo
echo "Opcjonalnie: dodaj do PATH:"
echo "  ${YELLOW}sudo ln -s $LAUNCHER /usr/local/bin/vibe${NC}"
