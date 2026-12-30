#!/bin/bash
# Step 1: download (macOS). The first run also installs what is needed.
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
export PYTHONDONTWRITEBYTECODE=1
VENV="$HOME/.judgment-scraper/venv"
PY="$VENV/bin/python"
[ -f config.yaml ] || cp config.example.yaml config.yaml

finish() {
    echo
    read -r -p "Press Return to close."
    exit "$1"
}

# install on the first run, and again when an update changes requirements.txt
if [ ! -x "$PY" ] || ! cmp -s requirements.txt "$VENV/requirements.txt"; then
    BASE=""
    for candidate in python3.12 python3.13 python3.11 python3.10 python3; do
        if "$candidate" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
            BASE="$candidate"
            break
        fi
    done
    if [ -z "$BASE" ]; then
        echo "Python 3.10 or newer is required: https://www.python.org/downloads/"
        finish 1
    fi
    echo "Installing packages into $VENV (a few minutes the first time)"
    "$BASE" -m venv "$VENV" && "$PY" -m pip install -r requirements.txt || {
        echo "Installation failed."
        finish 1
    }
    cp requirements.txt "$VENV/requirements.txt"
fi

"$PY" -m judgment_scraper download
finish $?
