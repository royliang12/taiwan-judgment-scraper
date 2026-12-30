#!/bin/bash
# Step 2: build the tables from the files already downloaded (macOS).
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
export PYTHONDONTWRITEBYTECODE=1
PY="$HOME/.judgment-scraper/venv/bin/python"
if [ -x "$PY" ]; then
    "$PY" -m judgment_scraper structure
else
    echo "Run run_scraper.command first."
fi
echo
read -r -p "Press Return to close."
