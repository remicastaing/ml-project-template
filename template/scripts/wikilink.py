"""Pose et vérifie les wikilinks vers les notes de `docs/concepts/` dans tout le vault.

Le lexique n'est pas maintenu à la main : il est dérivé du titre et du champ `aliases:`
de chaque note de concept (« IPCW » → [[Pondération IPCW]], « E90 » → [[Indice de
calibration intégré]]). Seuls les termes trop courts ou ambigus dans ce vault précis
sont listés à part, dans `docs/.wikilex.toml`.

Le lieur ne pose qu'**un lien par note cible et par fichier** — la première occurrence
dans le corps du texte, jamais dans le front matter, les blocs de code, les titres,
les URL ni un lien existant. Le texte de la prose est conservé tel quel : si le terme
rencontré n'est pas le titre de la note, l'alias est gardé en libellé
(`[[Pondération IPCW|IPCW]]`).

Usage :
    python scripts/wikilink.py docs/                 # rapport : mentions non liées, liens cassés, orphelins
    python scripts/wikilink.py docs/ --diff          # aperçu des liens qui seraient posés
    python scripts/wikilink.py docs/ --write         # applique
    python scripts/wikilink.py docs/journal/2026-07-29.md

Interrogation du graphe (les mêmes tables de résolution, sans rien écrire) :
    python scripts/wikilink.py resolve IPCW              # [[IPCW]] → quel fichier ?
    python scripts/wikilink.py backlinks "Pondération IPCW"   # qui cite cette note ?
    python scripts/wikilink.py tag mimic/hosp            # notes portant ce tag (ou un sous-tag)
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
import tomllib
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

VAULT = Path("docs")
CONFIG = VAULT / ".wikilex.toml"
SKIP_DIRS = {"templates"}

FRONT_MATTER = re.compile(r"\A---\n.*?\n---", re.S)
FENCE = re.compile(r"^ {0,3}(```|~~~).*?^ {0,3}\1", re.S | re.M)
INLINE_CODE = re.compile(r"`[^`\n]+`")
WIKILINK = re.compile(r"!?\[\[([^\]|#]+?)\\?(?:#[^\]|]*)?(?:\\?\|[^\]]*)?\]\]")
MD_LINK = re.compile(r"!?\[[^\]\n]*\]\([^)\n]*\)")
URL = re.compile(r"https?://\S+")
HEADING = re.compile(r"^ {0,3}#{1,6} .*$", re.M)
# Dans un tableau, le « | » d'un [[Note|alias]] couperait la colonne : on n'y touche pas.
TABLE_ROW = re.compile(r"^ {0,3}\|.*$", re.M)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


@dataclass(frozen=True)
class Term:
    """Un terme du lexique et la note vers laquelle il pointe."""

    text: str
    note: str
    case_sensitive: bool

    @property
    def pattern(self) -> re.Pattern[str]:
        flags = 0 if self.case_sensitive else re.IGNORECASE
        return re.compile(rf"(?<![\w\-]){re.escape(self.text)}(?![\w\-])", flags)


def key(text: str) -> str:
    """Clé de comparaison : casse ignorée et accents normalisés.

    macOS stocke les noms de fichiers en NFC décomposé (« e » + accent combinant) alors
    que le texte des notes est en NFC composé : sans normalisation, [[Période de
    blanking]] paraîtrait cassé alors que la note existe.
    """
    return unicodedata.normalize("NFC", text).casefold()


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def load_config(vault: Path) -> dict:
    path = vault / CONFIG.name
    if not path.exists():
        return {"ignore": [], "case_sensitive_max_length": 4}
    return tomllib.loads(path.read_text(encoding="utf-8"))


def aliases_of(text: str) -> list[str]:
    front = FRONT_MATTER.match(text)
    if not front:
        return []
    field = re.search(r"^aliases:\s*\[(.*?)\]", front.group(0), re.M)
    if not field:
        return []
    return [alias.strip().strip("\"'") for alias in field.group(1).split(",") if alias.strip()]


def build_lexicon(vault: Path, config: dict) -> tuple[list[Term], dict[str, str]]:
    """Retourne (termes à lier, table de résolution des cibles de wikilink)."""
    ignore = {key(term) for term in config.get("ignore", [])}
    max_len = config.get("case_sensitive_max_length", 4)
    terms: list[Term] = []
    resolve: dict[str, str] = {}

    # Toutes les cibles possibles d'un wikilink, pas seulement les notes : un embed
    # d'image (![[…/figures/auc_forest.png]]) pointe vers un fichier bien réel.
    for path in sorted(vault.rglob("*")):
        if not path.is_file() or set(path.relative_to(vault).parts[:-1]) & SKIP_DIRS:
            continue
        relative = path.relative_to(vault).as_posix()
        parts = relative.split("/")
        # Obsidian résout un chemin partiel dès qu'il termine le chemin réel
        # (« sensitivities/index » suffit pour reference/sensitivities/index.md).
        suffixes = ["/".join(parts[i:]) for i in range(len(parts))]
        for target in (path.stem, path.name, *suffixes):
            resolve.setdefault(key(target), nfc(path.stem))
            resolve.setdefault(key(target.rsplit(".", 1)[0]), nfc(path.stem))

    seen: set[str] = set()
    for path in sorted((vault / "concepts").rglob("*.md")):
        if path.name.startswith("_"):
            continue
        text = path.read_text(encoding="utf-8")
        for candidate in [nfc(path.stem), *aliases_of(text)]:
            resolve.setdefault(key(candidate), nfc(path.stem))
            if key(candidate) in ignore or key(candidate) in seen:
                continue
            seen.add(key(candidate))
            terms.append(
                Term(
                    text=candidate,
                    note=nfc(path.stem),
                    case_sensitive=len(candidate) <= max_len or candidate.isupper(),
                )
            )
    # Le plus long d'abord : « AUC(t) » gagne sur « AUC », « FA incidente » sur « FA ».
    terms.sort(key=lambda term: -len(term.text))
    return terms, resolve


def ambiguous_names(vault: Path) -> set[str]:
    """Noms de base portés par plusieurs fichiers du vault.

    Trois notes s'appellent `_MOC.md`, plusieurs `index.md` : pour celles-là, écrire le
    chemin n'est pas une entorse à la convention « lier par nom », c'est la seule façon
    de désigner la bonne. L'audit doit donc se taire.
    """
    counts: Counter[str] = Counter()
    for path in vault.rglob("*"):
        if not path.is_file() or set(path.relative_to(vault).parts[:-1]) & SKIP_DIRS:
            continue
        counts[key(path.stem)] += 1
        counts[key(path.name)] += 1
    return {name for name, total in counts.items() if total > 1}


def _mask(text: str, patterns) -> list[bool]:
    mask = [False] * len(text)
    for pattern in patterns:
        for match in pattern.finditer(text):
            for i in range(match.start(), match.end()):
                mask[i] = True
    return mask


# Zones où le Markdown n'est pas interprété : un [[lien]] qu'on y trouve est du texte cité,
# pas un lien — typiquement une note qui documente la convention en montrant un exemple.
NOT_MARKUP = (FRONT_MATTER, FENCE, HTML_COMMENT, INLINE_CODE)


def protected(text: str) -> list[bool]:
    """Masque des positions où aucun lien ne doit être posé."""
    return _mask(text, (*NOT_MARKUP, WIKILINK, MD_LINK, URL, HEADING, TABLE_ROW))


def real_links(text: str):
    """Wikilinks effectivement actifs : ceux hors code, front matter et commentaires."""
    mask = _mask(text, NOT_MARKUP)
    for match in WIKILINK.finditer(text):
        if not any(mask[match.start() : match.end()]):
            yield match.group(1)


def linked_notes(text: str, resolve: dict[str, str]) -> set[str]:
    """Notes déjà citées par un wikilink dans ce fichier (alias résolus)."""
    return {
        resolve[key(target.strip())]
        for target in real_links(text)
        if key(target.strip()) in resolve
    }


def find_insertions(text: str, terms: list[Term], self_note: str, resolve: dict[str, str]):
    """Première occurrence liable de chaque note encore absente du fichier."""
    mask = protected(text)
    done = linked_notes(text, resolve) | {self_note}
    found: list[tuple[int, int, str]] = []  # (début, fin, remplacement)
    taken: list[tuple[int, int]] = []

    for term in terms:
        if term.note in done:
            continue
        for match in term.pattern.finditer(text):
            start, end = match.span()
            if any(mask[start:end]):
                continue
            if any(start < other_end and other_start < end for other_start, other_end in taken):
                continue
            label = match.group(0)
            replacement = f"[[{term.note}]]" if label == term.note else f"[[{term.note}|{label}]]"
            found.append((start, end, replacement))
            taken.append((start, end))
            done.add(term.note)
            break
    return sorted(found)


def apply(text: str, insertions) -> str:
    for start, end, replacement in reversed(insertions):
        text = text[:start] + replacement + text[end:]
    return text


def audit_links(
    text: str,
    resolve: dict[str, str],
    allowed: set[str],
    ambiguous: set[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Sépare les liens qui ne résolvent vers rien de ceux qui pointent par chemin."""
    ambiguous = ambiguous or set()
    dangling, by_path = set(), set()
    for raw in real_links(text):
        target = raw.strip()
        if key(target) in allowed:
            continue
        basename = Path(target).name
        if key(target) not in resolve:
            dangling.add(target)
        # Un embed d'image se désigne forcément par son chemin, et un nom porté par
        # plusieurs fichiers ne peut pas se désigner autrement : la convention « lier par
        # nom » ne vaut que pour les notes au nom unique.
        elif key(basename) in ambiguous or key(Path(target).stem) in ambiguous:
            continue
        elif "/" in target and (target.lower().endswith(".md") or "." not in basename):
            by_path.add(target)
    return sorted(dangling), sorted(by_path)


def iter_md(targets: list[Path]) -> list[Path]:
    files: list[Path] = []
    for target in targets:
        candidates = sorted(target.rglob("*.md")) if target.is_dir() else [target]
        files.extend(p for p in candidates if p.suffix == ".md" and not set(p.parts) & SKIP_DIRS)
    return files


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def tags_of(text: str) -> list[str]:
    """Tags déclarés en front matter, forme en ligne (`tags: [a, b]`) ou en liste YAML."""
    front = FRONT_MATTER.match(text)
    if not front:
        return []
    inline = re.search(r"^tags:\s*\[(.*?)\]", front.group(0), re.M)
    if inline:
        return [t.strip().strip("\"'").lstrip("#") for t in inline.group(1).split(",") if t.strip()]
    block = re.search(r"^tags:\s*\n((?:[ \t]+-[^\n]*\n?)+)", front.group(0), re.M)
    if block:
        return [line.split("-", 1)[1].strip().strip("\"'").lstrip("#") for line in block.group(1).splitlines()]
    return []


def files_of(vault: Path, note: str) -> list[Path]:
    """Fichiers du vault dont le nom de base est `note` (plusieurs si le nom est ambigu)."""
    return sorted(
        p
        for p in vault.rglob("*")
        if p.is_file()
        and key(p.stem) == key(note)
        and not set(p.relative_to(vault).parts[:-1]) & SKIP_DIRS
    )


def cmd_resolve(vault: Path, resolve: dict[str, str], name: str) -> int:
    note = resolve.get(key(name.strip()))
    if note is None:
        print(f"✗ [[{name}]] ne résout vers rien", file=sys.stderr)
        return 1
    paths = files_of(vault, note)
    if len(paths) > 1:
        print(f"⚠ nom ambigu ({len(paths)} fichiers) — lier par chemin :", file=sys.stderr)
    for path in paths:
        print(path.relative_to(vault).as_posix())
    return 0


def cmd_backlinks(vault: Path, resolve: dict[str, str], name: str) -> int:
    note = resolve.get(key(name.strip()))
    if note is None:
        print(f"✗ [[{name}]] ne résout vers rien", file=sys.stderr)
        return 1
    hits: list[tuple[Path, int]] = []
    for path in iter_md([vault]):
        if key(path.stem) == key(note):
            continue
        text = path.read_text(encoding="utf-8")
        n = sum(1 for target in real_links(text) if resolve.get(key(target.strip())) == note)
        if n:
            hits.append((path, n))
    for path, n in hits:
        print(f"{path.relative_to(vault).as_posix()}\t{n}")
    print(f"{len(hits)} note(s) citent [[{note}]]", file=sys.stderr)
    return 0


def cmd_tag(vault: Path, tag: str) -> int:
    wanted = key(tag.strip().lstrip("#"))
    hits: list[Path] = []
    for path in iter_md([vault]):
        if any(key(t) == wanted or key(t).startswith(wanted + "/") for t in tags_of(path.read_text(encoding="utf-8"))):
            hits.append(path)
    for path in hits:
        print(path.relative_to(vault).as_posix())
    print(f"{len(hits)} note(s) taguée(s) #{tag.lstrip('#')}", file=sys.stderr)
    return 0


QUERIES = {"resolve", "backlinks", "tag"}


def query() -> int:
    parser = argparse.ArgumentParser(prog="wikilink.py", description="Interroge le graphe du vault.")
    parser.add_argument("--vault", type=Path, default=VAULT, help="racine du vault (défaut : docs/)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("resolve", help="fichier(s) vers le(s)quel(s) un nom de wikilink résout").add_argument("name")
    sub.add_parser("backlinks", help="notes qui citent une note (alias résolus)").add_argument("name")
    sub.add_parser("tag", help="notes portant un tag de front matter, sous-tags compris").add_argument("tag")
    args = parser.parse_args()
    _, resolve = build_lexicon(args.vault, load_config(args.vault))
    if args.command == "resolve":
        return cmd_resolve(args.vault, resolve, args.name)
    if args.command == "backlinks":
        return cmd_backlinks(args.vault, resolve, args.name)
    return cmd_tag(args.vault, args.tag)


def main() -> int:
    # Les sous-commandes d'interrogation ont leur propre analyseur ; l'audit historique
    # (`wikilink.py <chemins> [--diff|--write]`) garde son interface, que le hook et la
    # tâche pixi appellent.
    argv = sys.argv[1:]
    if argv[:1] and argv[0] in QUERIES or argv[:1] == ["--vault"] and argv[2:3] and argv[2] in QUERIES:
        return query()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--write", action="store_true", help="pose les liens manquants")
    parser.add_argument("--diff", action="store_true", help="affiche le diff unifié")
    parser.add_argument("--vault", type=Path, default=VAULT, help="racine du vault (défaut : docs/)")
    args = parser.parse_args()

    config = load_config(args.vault)
    terms, resolve = build_lexicon(args.vault, config)
    allowed = {key(target) for target in config.get("allow_dangling", [])}
    ambiguous = ambiguous_names(args.vault)
    files = iter_md(args.paths)

    missing = broken = by_path_total = 0
    cited: set[str] = set()

    for path in files:
        text = path.read_text(encoding="utf-8")
        cited |= linked_notes(text, resolve)
        insertions = find_insertions(text, terms, nfc(path.stem), resolve)
        dangling, by_path = audit_links(text, resolve, allowed, ambiguous)
        if not insertions and not dangling and not by_path:
            continue

        missing += len(insertions)
        broken += len(dangling)
        by_path_total += len(by_path)
        after = apply(text, insertions)

        if args.diff:
            sys.stdout.writelines(
                difflib.unified_diff(
                    text.splitlines(keepends=True),
                    after.splitlines(keepends=True),
                    fromfile=f"a/{path}",
                    tofile=f"b/{path}",
                )
            )
        else:
            print(path)
            for start, _, replacement in insertions:
                print(f"  ~ l.{line_of(text, start):<5} mention non liée → {replacement}")
            for target in dangling:
                print(f"  ✗ lien cassé : [[{target}]]")
            for target in by_path:
                print(f"  ⚠ lien par chemin : [[{target}]] → lier par nom")

        if args.write and insertions:
            path.write_text(after, encoding="utf-8")

    # Un concept n'est orphelin que si RIEN dans le vault ne le cite : la question n'a de
    # sens que sur un scan complet, pas sur le fichier isolé que vient d'écrire un hook.
    orphans = (
        [
            nfc(p.stem)
            for p in sorted((args.vault / "concepts").rglob("*.md"))
            if not p.name.startswith("_") and nfc(p.stem) not in cited
        ]
        if any(p.is_dir() for p in args.paths)
        else []
    )
    if orphans and not args.diff:
        print("\nConcepts jamais cités :")
        for note in orphans:
            print(f"  · {note}")

    verb = "posé(s)" if args.write else "à poser"
    print(
        f"\n{len(files)} fichier(s) analysé(s) — {missing} lien(s) {verb}, "
        f"{broken} lien(s) cassé(s), {by_path_total} lien(s) par chemin, "
        f"{len(orphans)} concept(s) orphelin(s)",
        file=sys.stderr,
    )
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
