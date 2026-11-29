#!/bin/zsh
# Aggiorna gli orari dal Mac e li pubblica.
# Il sito UNICAS blocca i server di GitHub, quindi gli orari si scaricano da qui;
# GitHub si occupa solo di pubblicare il sito a ogni push.
# Lo lancia ogni notte ~/Library/LaunchAgents/it.unicas.aule.plist (vedi README).
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
cd "$(dirname "$0")/.."

echo "=== $(date '+%Y-%m-%d %H:%M') ==="
git pull --rebase --quiet origin main
.venv/bin/python scripts/aggiorna_orari.py
git add data/
if git diff --cached --quiet; then
  echo "Nessuna novità."
  exit 0
fi
# firmato come il bot di GitHub, così nella cronologia pubblica non compare il tuo nome
git -c user.name="github-actions[bot]" \
    -c user.email="41898333+github-actions[bot]@users.noreply.github.com" \
    commit --quiet -m "Aggiorna orari aule"
git push --quiet origin HEAD:main
echo "Dati aggiornati e pubblicati."
