#!/usr/bin/env bash
# Hook PostToolUse : signale les wikilinks manquants ou cassés dans la note qui vient
# d'être écrite, sans rien modifier (mode avertissement). Le rapport part sur stderr avec
# le code 2, que Claude Code renvoie à l'agent : les liens sont donc posés sciemment,
# pas en douce. Pour basculer en pose automatique, ajouter --write à l'appel ci-dessous.
set -euo pipefail

root="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"

file=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null || true)

# Seules les notes du vault sont concernées.
case "$file" in
  *.md) [ -f "$file" ] || exit 0 ;;
  *) exit 0 ;;
esac
case "$(cd "$(dirname "$file")" && pwd)" in
  "$root"/docs|"$root"/docs/*) ;;
  *) exit 0 ;;
esac

report=$(python3 "$root/scripts/wikilink.py" "$file" --vault "$root/docs" 2>/dev/null || true)

if [ -n "$report" ]; then
  printf 'Wikilinks à revoir (lexique dérivé de docs/concepts/, exceptions dans docs/.wikilex.toml) :\n%s\n' "$report" >&2
  exit 2
fi

exit 0
