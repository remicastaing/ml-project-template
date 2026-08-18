"""Déplie les paragraphes Markdown hard-wrappés : une ligne source = un paragraphe.

Les retours à ligne posés au milieu d'une phrase (« hard wrap » à 80 ou 100 colonnes)
sont invisibles au rendu mais rendent l'édition Obsidian et les diffs git pénibles.
Ce script les supprime en recollant les lignes d'un même paragraphe, sans toucher à
ce qui dépend de la mise en page : front matter, blocs de code, tableaux, titres,
règles horizontales, sauts de ligne explicites (deux espaces en fin de ligne ou `\\`),
et titres de callouts Obsidian (`> [!NOTE] …`).

Usage :
    python scripts/md_unwrap.py docs/                 # aperçu : liste les fichiers concernés
    python scripts/md_unwrap.py docs/ --write         # applique
    python scripts/md_unwrap.py docs/concepts/X.md --diff
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+\S")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
HR = re.compile(r"^\s{0,3}(-{3,}|\*{3,}|_{3,})\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
TABLE = re.compile(r"^\s*\|")
QUOTE = re.compile(r"^(\s*>+\s?)(.*)$")
CALLOUT = re.compile(r"^\s*>+\s*\[!")
HTML = re.compile(r"^\s*<")
HARD_BREAK = re.compile(r"(  +|\\)$")


def _flush(buf: list[str], out: list[str]) -> None:
    """Recolle le paragraphe en attente sur une seule ligne."""
    if buf:
        out.append(" ".join(part.strip() for part in buf))
        buf.clear()


def unwrap(text: str) -> str:
    lines = text.split("\n")
    out: list[str] = []
    buf: list[str] = []  # paragraphe en cours de recollage
    prefix = ""  # marqueur à réémettre (puce, citation) — déjà dans buf[0]
    i = 0

    # Front matter YAML : recopié tel quel.
    if lines and lines[0].strip() == "---":
        end = next((j for j in range(1, len(lines)) if lines[j].strip() == "---"), None)
        if end is not None:
            out.extend(lines[: end + 1])
            i = end + 1

    in_fence = False
    fence_marker = ""
    quote_depth = 0  # profondeur de citation du paragraphe en cours (0 = hors citation)

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if in_fence:
            out.append(line)
            if stripped.startswith(fence_marker):
                in_fence = False
            i += 1
            continue

        if FENCE.match(line):
            _flush(buf, out)
            in_fence = True
            fence_marker = stripped[:3]
            out.append(line)
            i += 1
            continue

        # Structures à préserver ligne à ligne.
        if (
            not stripped
            or stripped.rstrip(">").strip() == ""  # ligne `>` seule : séparateur de citation
            or HEADING.match(line)
            or HR.match(line)
            or TABLE.match(line)
            or HTML.match(line)
            or CALLOUT.match(line)
        ):
            _flush(buf, out)
            quote_depth = 0
            out.append(line)
            i += 1
            continue

        # Bloc de code indenté (4 espaces) hors contexte de liste.
        if not buf and line.startswith("    "):
            out.append(line)
            i += 1
            continue

        quote = QUOTE.match(line)
        item = LIST_ITEM.match(line)

        if quote:
            depth = quote.group(1).count(">")
            if buf and depth == quote_depth:
                # Suite du même bloc de citation : on recolle sans le marqueur.
                buf.append(quote.group(2))
            else:
                _flush(buf, out)
                quote_depth = depth
                buf.append(line)
        elif item:
            _flush(buf, out)
            quote_depth = 0
            prefix = item.group(0)[: item.end(2) + 1]
            buf.append(line)
        elif buf:
            # Continuation du paragraphe / de l'item en cours.
            buf.append(line)
        else:
            prefix = ""
            buf.append(line)

        # Un saut de ligne explicite ferme le paragraphe sans le recoller davantage.
        if HARD_BREAK.search(line):
            out.append("\n".join(buf) if len(buf) > 1 else buf[0])
            buf.clear()

        i += 1

    _flush(buf, out)
    return "\n".join(out)


def _iter_md(targets: list[Path]) -> list[Path]:
    files: list[Path] = []
    for target in targets:
        if target.is_dir():
            files.extend(sorted(target.rglob("*.md")))
        elif target.suffix == ".md":
            files.append(target)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--write", action="store_true", help="écrit les fichiers modifiés")
    parser.add_argument("--diff", action="store_true", help="affiche le diff unifié")
    args = parser.parse_args()

    changed = 0
    for path in _iter_md(args.paths):
        before = path.read_text(encoding="utf-8")
        after = unwrap(before)
        if before == after:
            continue
        changed += 1
        if args.diff:
            sys.stdout.writelines(
                difflib.unified_diff(
                    before.splitlines(keepends=True),
                    after.splitlines(keepends=True),
                    fromfile=f"a/{path}",
                    tofile=f"b/{path}",
                )
            )
        else:
            print(path)
        if args.write:
            path.write_text(after, encoding="utf-8")

    print(f"\n{changed} fichier(s) {'modifié(s)' if args.write else 'à déplier'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
