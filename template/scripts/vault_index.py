"""Tient à jour les cartes (`_MOC.md`) et l'index du vault par COMPLÉTION, jamais par régénération.

Le problème que ce script résout : une note créée dans `concepts/`, `lectures/`, `journal/`,
`decisions/` ou `cours/` n'apparaît dans sa carte (ou dans `index.md`) que si quelqu'un y pense.
Personne n'y pense toujours — au moment d'écrire ce script, 8 ADR, 6 concepts et 4 lectures
manquaient à l'appel. Le script parcourt les notes déclarées dans `docs/.vault-index.toml`,
vérifie que chacune est citée dans sa carte, et insère celles qui manquent à la bonne place de
la bonne section. Il ne touche à aucune ligne existante : les cartes restent des documents
rédigés (sections thématiques, résumés à la main), le script ne fait qu'y ajouter les absents.

Ce qu'une note peut déclarer dans son front matter pour guider l'insertion :
    summary: "une ligne"   → devient le « — résumé » de l'entrée (sinon : le titre H1 s'il diffère du nom)
    theme: "Analyse de survie"  → section d'accueil dans la carte (sinon : la section par défaut du TOML)

Usage :
    python scripts/vault_index.py                 # rapport : ce qui manque, carte par carte
    python scripts/vault_index.py --diff          # aperçu des insertions
    python scripts/vault_index.py --write         # applique
    python scripts/vault_index.py --check         # code de sortie 1 si une note manque (audit)
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_VAULT = Path(__file__).resolve().parents[1] / "docs"
CONFIG_NAME = ".vault-index.toml"

_WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_ITEM = re.compile(r"^- \[\[([^\]|#]+)")
_ADR_PREFIX = re.compile(r"^\d{4}\s*[—–-]\s*")


@dataclass
class MapSpec:
    """Une carte à tenir : quelles notes, quel fichier, quelle section d'accueil, quel ordre."""

    notes: str
    carte: str
    section: str
    ordre: str = "nom"  # "nom" (tri sur le nom de fichier) | "fin" (ajout en fin de section)
    lien: str = "nom"  # "nom" ([[Nom]]) | "chemin" ([[dossier/nom|Titre]])


@dataclass
class Note:
    path: Path
    name: str  # nom de fichier sans extension — c'est ce que [[…]] résout
    relpath: str  # chemin relatif au vault sans extension
    title: str | None
    front: dict[str, str] = field(default_factory=dict)


@dataclass
class Insertion:
    carte: Path
    line: str
    section: str
    note: str


# --------------------------------------------------------------------------- lecture


def load_config(path: Path) -> list[MapSpec]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return [MapSpec(**entry) for entry in data.get("carte", [])]


def parse_front_matter(text: str) -> dict[str, str]:
    """Front matter YAML réduit aux clés scalaires (`clé: valeur`), sans dépendance externe."""
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end < 0:
        return {}
    front: dict[str, str] = {}
    for line in text[4:end].splitlines():
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if not m:
            continue
        value = m.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        front[m.group(1)] = value
    return front


def first_heading(text: str) -> str | None:
    for line in text.splitlines():
        m = _HEADING.match(line)
        if m and len(m.group(1)) == 1:
            return m.group(2)
    return None


def nfc(s: str) -> str:
    """macOS stocke les noms de fichiers en NFD, les notes citent en NFC : on compare en NFC."""
    return unicodedata.normalize("NFC", s)


def read_note(vault: Path, path: Path) -> Note:
    text = path.read_text(encoding="utf-8")
    return Note(
        path=path,
        name=nfc(path.stem),
        relpath=nfc(path.relative_to(vault).with_suffix("").as_posix()),
        title=first_heading(text),
        front=parse_front_matter(text),
    )


def collect_notes(vault: Path, spec: MapSpec) -> list[Note]:
    """Les notes du glob, moins les cartes elles-mêmes (`_MOC.md`, l'`index.md` racine, la carte visée)."""
    skipped = {(vault / "index.md").resolve(), (vault / spec.carte).resolve()}
    paths = [p for p in sorted(vault.glob(spec.notes)) if p.stem != "_MOC" and p.resolve() not in skipped]
    return [read_note(vault, p) for p in paths]


def linked_targets(text: str) -> set[str]:
    return {nfc(m.group(1).strip()) for m in _WIKILINK.finditer(text)}


# --------------------------------------------------------------------------- l'entrée à insérer


def summary_for(note: Note) -> str | None:
    if note.front.get("summary"):
        return note.front["summary"]
    if note.title and note.title.strip().casefold() != note.name.casefold():
        return _ADR_PREFIX.sub("", note.title.strip())
    return None


def entry_line(note: Note, spec: MapSpec) -> str:
    if spec.lien == "chemin":
        label = note.title or note.name
        line = f"- [[{note.relpath}|{label}]]"
        summary = note.front.get("summary")
    else:
        line = f"- [[{note.name}]]"
        summary = summary_for(note)
    return f"{line} — {summary}" if summary else line


# --------------------------------------------------------------------------- la carte


def section_bounds(lines: list[str], title: str) -> tuple[int, int] | None:
    """(indice du titre, indice de fin exclusive) de la section `## title`, ou None."""
    start = None
    for i, line in enumerate(lines):
        m = _HEADING.match(line)
        if not m:
            continue
        if start is None:
            if len(m.group(1)) == 2 and nfc(m.group(2).strip()) == nfc(title):
                start = i
        elif len(m.group(1)) <= 2:
            return start, i
    return (start, len(lines)) if start is not None else None


def ensure_section(lines: list[str], title: str) -> tuple[int, int]:
    bounds = section_bounds(lines, title)
    if bounds:
        return bounds
    if lines and lines[-1].strip():
        lines.append("")
    lines.append(f"## {title}")
    return len(lines) - 1, len(lines)


def insertion_index(lines: list[str], start: int, end: int, name: str, ordre: str) -> int:
    items = [(i, _ITEM.match(lines[i]).group(1).strip()) for i in range(start + 1, end) if _ITEM.match(lines[i])]
    if not items:
        i = start + 1
        while i < end and not lines[i].strip():
            i += 1
        return i if i == start + 1 else start + 2  # après le blanc qui suit le titre, s'il existe
    if ordre == "nom":
        for i, target in items:
            if nfc(Path(target).name) > name:
                return i
    return items[-1][0] + 1


def plan_map(vault: Path, spec: MapSpec) -> tuple[Path, list[str], list[Insertion]]:
    """Calcule les lignes de la carte après complétion, sans rien écrire."""
    carte = vault / spec.carte
    lines = carte.read_text(encoding="utf-8").split("\n") if carte.exists() else []
    trailing_newline = bool(lines) and lines[-1] == ""
    if trailing_newline:
        lines = lines[:-1]
    listed = linked_targets("\n".join(lines))
    insertions: list[Insertion] = []
    for note in collect_notes(vault, spec):
        if note.name in listed or note.relpath in listed:
            continue
        section = note.front.get("theme") or spec.section
        if section != spec.section and section_bounds(lines, section) is None:
            section = spec.section
        start, end = ensure_section(lines, section)
        line = entry_line(note, spec)
        at = insertion_index(lines, start, end, note.name, spec.ordre)
        lines.insert(at, line)
        if at + 1 < len(lines) and _HEADING.match(lines[at + 1]):
            lines.insert(at + 1, "")  # une section fraîchement peuplée reste séparée de la suivante
        insertions.append(Insertion(carte, line, section, note.relpath if spec.lien == "chemin" else note.name))
        listed.add(note.name)
    return carte, lines + ([""] if trailing_newline or insertions else []), insertions


# --------------------------------------------------------------------------- CLI


def run(vault: Path, config: Path, mode: str) -> int:
    total = 0
    for spec in load_config(config):
        carte, new_lines, insertions = plan_map(vault, spec)
        if not insertions:
            continue
        total += len(insertions)
        rel = carte.relative_to(vault).as_posix()
        if mode == "diff":
            old = carte.read_text(encoding="utf-8").splitlines(keepends=True) if carte.exists() else []
            new = "\n".join(new_lines).splitlines(keepends=True)
            sys.stdout.writelines(difflib.unified_diff(old, new, f"a/{rel}", f"b/{rel}"))
        elif mode == "write":
            carte.write_text("\n".join(new_lines), encoding="utf-8")
            for ins in insertions:
                print(f"{rel} · {ins.section} : + {ins.note}")
        else:
            for ins in insertions:
                print(f"{rel} · {ins.section} : manque {ins.note}")
    if mode in ("report", "check"):
        print(f"{total} entrée(s) manquante(s)" if total else "Cartes et index à jour.")
    elif mode == "write":
        print(f"{total} entrée(s) insérée(s)" if total else "Cartes et index à jour.")
    return 1 if mode == "check" and total else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--vault", type=Path, default=DEFAULT_VAULT)
    parser.add_argument("--config", type=Path, default=None, help=f"défaut : <vault>/{CONFIG_NAME}")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="insère les entrées manquantes")
    group.add_argument("--diff", action="store_true", help="aperçu des insertions")
    group.add_argument("--check", action="store_true", help="code de sortie 1 si une entrée manque")
    args = parser.parse_args()
    mode = "write" if args.write else "diff" if args.diff else "check" if args.check else "report"
    return run(args.vault, args.config or args.vault / CONFIG_NAME, mode)


if __name__ == "__main__":
    sys.exit(main())
