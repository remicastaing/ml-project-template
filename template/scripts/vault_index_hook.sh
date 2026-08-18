#!/usr/bin/env bash
# Hook PostToolUse : après l'écriture d'une note sous docs/, complète les cartes (_MOC.md) et
# l'index avec les notes qui n'y figurent pas encore (scripts/vault_index.py --write). Le script
# n'insère que des entrées manquantes, jamais ne modifie une ligne existante ; il est idempotent.
# Quand il a inséré quelque chose, il le dit sur stderr avec le code 2, que Claude Code renvoie
# à l'agent : la ligne insérée porte un résumé dérivé du titre, que l'agent (ou Rémi) peut affiner.
set -euo pipefail

root="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"

file=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null || true)

case "$file" in
  *.md) [ -f "$file" ] || exit 0 ;;
  *) exit 0 ;;
esac
case "$(cd "$(dirname "$file")" && pwd)" in
  "$root"/docs|"$root"/docs/*) ;;
  *) exit 0 ;;
esac

report=$(python3 "$root/scripts/vault_index.py" --vault "$root/docs" --write 2>/dev/null | grep ' : + ' || true)

if [ -n "$report" ]; then
  printf 'Cartes/index complétés (résumé dérivé du titre — à affiner si besoin) :\n%s\n' "$report" >&2
  exit 2
fi

exit 0
