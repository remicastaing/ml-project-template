#!/usr/bin/env bash
# Hook PostToolUse : déplie le Markdown écrit par Claude Code (une ligne = un paragraphe).
# Lit le JSON du hook sur stdin, n'agit que sur les fichiers .md du projet, et reste
# silencieux (le script est idempotent : rien à faire si le fichier est déjà déplié).
set -euo pipefail

root="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"

file=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null || true)

case "$file" in
  *.md) [ -f "$file" ] && python3 "$root/scripts/md_unwrap.py" --write "$file" >/dev/null 2>&1 ;;
esac

exit 0
