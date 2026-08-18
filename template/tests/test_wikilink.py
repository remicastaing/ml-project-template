"""Tests du lieur de wikilinks (scripts/wikilink.py).

Chaque test construit un mini-vault jetable : deux notes de concept avec leurs alias,
puis vérifie ce que le lieur fait — et surtout ce qu'il refuse de faire — sur du texte.
"""

from __future__ import annotations

import importlib.util
import sys
import unicodedata
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "wikilink.py"
_spec = importlib.util.spec_from_file_location("wikilink", SCRIPT)
wikilink = importlib.util.module_from_spec(_spec)
sys.modules["wikilink"] = wikilink  # requis par @dataclass, qui relit son propre module
_spec.loader.exec_module(wikilink)


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    concepts = tmp_path / "concepts"
    concepts.mkdir()
    (concepts / "Pondération IPCW.md").write_text(
        "---\naliases: [IPCW, pondération par probabilité inverse de censure]\n---\n# Pondération IPCW\n",
        encoding="utf-8",
    )
    (concepts / "Fibrillation atriale.md").write_text(
        "---\naliases: [FA, FA incidente]\n---\n# Fibrillation atriale\n", encoding="utf-8"
    )
    (concepts / "Indice de calibration intégré.md").write_text(
        "---\naliases: [ICI, E90]\n---\n# Indice de calibration intégré\n", encoding="utf-8"
    )
    (tmp_path / "journal").mkdir()
    return tmp_path


@pytest.fixture
def lexicon(vault: Path):
    return wikilink.build_lexicon(vault, {"ignore": [], "case_sensitive_max_length": 4})


def link(text: str, lexicon, self_note: str = "Note courante") -> str:
    terms, resolve = lexicon
    return wikilink.apply(text, wikilink.find_insertions(text, terms, self_note, resolve))


def test_pose_le_lien_sur_la_premiere_occurrence_seulement(lexicon):
    text = "L'IPCW corrige la censure. Sans IPCW, le label est faux. Enfin, IPCW encore."
    assert link(text, lexicon) == (
        "L'[[Pondération IPCW|IPCW]] corrige la censure. Sans IPCW, le label est faux. "
        "Enfin, IPCW encore."
    )


def test_le_titre_exact_est_lie_sans_libelle(lexicon):
    assert link("La Fibrillation atriale est fréquente.", lexicon) == (
        "La [[Fibrillation atriale]] est fréquente."
    )


def test_le_terme_le_plus_long_gagne(lexicon):
    # « FA incidente » doit l'emporter sur « FA », sinon le libellé serait tronqué.
    assert link("On modélise la FA incidente.", lexicon) == (
        "On modélise la [[Fibrillation atriale|FA incidente]]."
    )


@pytest.mark.parametrize(
    "text",
    [
        "---\naliases: [IPCW]\n---\n",  # front matter
        "```python\n# IPCW ici\n```\n",  # bloc de code
        "Voir `IPCW` dans le code.",  # code inline
        "## Pondération IPCW\n",  # titre
        "Déjà lié : [[Pondération IPCW|IPCW]].",  # lien existant
        "https://example.org/IPCW-explained",  # URL
        "Voir [le papier IPCW](https://example.org).",  # libellé d'un lien markdown
        "| modèle | IPCW |\n| --- | --- |\n",  # cellule de tableau (le « | » du libellé casserait la colonne)
    ],
)
def test_zones_protegees(text, lexicon):
    assert link(text, lexicon) == text


def test_un_seul_lien_par_note_meme_via_deux_alias(lexicon):
    text = "La FA est fréquente ; la fibrillation atriale aussi."
    assert link(text, lexicon).count("[[") == 1


def test_pas_d_auto_lien_dans_sa_propre_note(lexicon):
    text = "L'IPCW repondère les patients."
    assert link(text, lexicon, self_note="Pondération IPCW") == text


def test_la_casse_compte_pour_les_sigles_courts(lexicon):
    assert "[[Indice de calibration intégré|ICI]]" in link("Le ICI vaut 0,02.", lexicon)
    assert link("Le modèle s'arrête ici.", lexicon) == "Le modèle s'arrête ici."


def test_pas_de_lien_a_l_interieur_d_un_mot(lexicon):
    assert link("Le fichier ipcw_weights.py et FAible.", lexicon) == (
        "Le fichier ipcw_weights.py et FAible."
    )


def test_termes_ignores(vault):
    lexicon = wikilink.build_lexicon(vault, {"ignore": ["IPCW"], "case_sensitive_max_length": 4})
    assert link("L'IPCW corrige la censure.", lexicon) == "L'IPCW corrige la censure."


def test_liens_casses_et_liens_par_chemin(vault, lexicon):
    _, resolve = lexicon
    text = "[[Pondération IPCW]] [[concepts/Fibrillation atriale]] [[Note fantôme]] [[…]]"
    dangling, by_path = wikilink.audit_links(text, resolve, allowed={"…"})
    assert dangling == ["Note fantôme"]
    assert by_path == ["concepts/Fibrillation atriale"]


def test_un_lien_cite_dans_du_code_n_est_pas_un_lien(vault: Path, lexicon):
    """Une note qui documente la convention en montre des exemples : ce n'est pas des liens."""
    _, resolve = lexicon
    text = (
        "Éviter les wikilinks par chemin (`[[backlog/index.md]]`).\n\n"
        "```\n[[Note fantôme]]\n```\n\n"
        "Mais [[Note réelle]] compte.\n"
    )
    dangling, by_path = wikilink.audit_links(text, resolve, allowed=set())
    assert dangling == ["Note réelle"]  # seul le lien hors code est audité
    assert by_path == []


def test_un_nom_ambigu_se_designe_legitimement_par_son_chemin(vault: Path, lexicon):
    """Trois notes nommées _MOC.md : le chemin est obligatoire, pas une entorse."""
    _, resolve = lexicon
    for folder in ("concepts", "journal"):
        (vault / folder / "_MOC.md").write_text("# MOC\n", encoding="utf-8")
    (vault / "journal" / "unique.md").write_text("# unique\n", encoding="utf-8")
    terms, resolve = wikilink.build_lexicon(vault, {"ignore": []})
    ambiguous = wikilink.ambiguous_names(vault)

    text = "[[concepts/_MOC]] et [[journal/unique]]"
    dangling, by_path = wikilink.audit_links(text, resolve, allowed=set(), ambiguous=ambiguous)
    assert dangling == []
    assert by_path == ["journal/unique"]  # nom unique : le chemin est superflu


def test_le_pipe_echappe_des_tableaux_ne_casse_pas_la_cible(vault, lexicon):
    _, resolve = lexicon
    text = "| [[Pondération IPCW\\|IPCW]] | 0,71 |"
    assert wikilink.audit_links(text, resolve, allowed=set()) == ([], [])


def test_accents_decomposes_nfd(tmp_path: Path):
    """Sur macOS le nom de fichier est en NFD : la note doit rester résoluble."""
    concepts = tmp_path / "concepts"
    concepts.mkdir()
    nfd_name = unicodedata.normalize("NFD", "Période de blanking") + ".md"
    (concepts / nfd_name).write_text("---\naliases: [blanking]\n---\n", encoding="utf-8")
    terms, resolve = wikilink.build_lexicon(tmp_path, {"ignore": []})

    assert wikilink.audit_links("[[Période de blanking]]", resolve, allowed=set()) == ([], [])
    assert link("Une fenêtre de blanking de 30 jours.", (terms, resolve)) == (
        "Une fenêtre de [[Période de blanking|blanking]] de 30 jours."
    )


# --- Sous-commandes d'interrogation : resolve / backlinks / tag -------------------------


def test_resolve_suit_les_alias_et_signale_l_ambiguite(vault, capsys):
    (vault / "journal" / "index.md").write_text("# j\n", encoding="utf-8")
    (vault / "index.md").write_text("# racine\n", encoding="utf-8")
    _, resolve = wikilink.build_lexicon(vault, {"ignore": []})

    assert wikilink.cmd_resolve(vault, resolve, "IPCW") == 0
    assert capsys.readouterr().out.strip() == "concepts/Pondération IPCW.md"

    assert wikilink.cmd_resolve(vault, resolve, "index") == 0
    out, err = capsys.readouterr()
    assert out.split() == ["index.md", "journal/index.md"]
    assert "ambigu" in err

    assert wikilink.cmd_resolve(vault, resolve, "Inconnue") == 1


def test_backlinks_resout_les_alias_et_ignore_l_auto_citation(vault, capsys):
    (vault / "journal" / "a.md").write_text("Voir [[IPCW]] puis [[Pondération IPCW|la note]].\n", encoding="utf-8")
    (vault / "journal" / "b.md").write_text("Rien à voir, `[[IPCW]]` est du code.\n", encoding="utf-8")
    (vault / "concepts" / "Pondération IPCW.md").write_text(
        "---\naliases: [IPCW]\n---\n[[Pondération IPCW]] se cite.\n", encoding="utf-8"
    )
    _, resolve = wikilink.build_lexicon(vault, {"ignore": []})

    assert wikilink.cmd_backlinks(vault, resolve, "ipcw") == 0
    out, err = capsys.readouterr()
    assert out.strip() == "journal/a.md\t2"
    assert "1 note(s)" in err


def test_tag_prend_les_deux_formes_yaml_et_les_sous_tags(vault, capsys):
    (vault / "journal" / "inline.md").write_text("---\ntags: [mimic, mimic/hosp]\n---\n", encoding="utf-8")
    (vault / "journal" / "bloc.md").write_text("---\ntags:\n  - mimic/ecg\n  - autre\n---\n", encoding="utf-8")
    (vault / "journal" / "sans.md").write_text("---\ntags: [concept]\n---\n#mimic dans le corps ne compte pas\n", encoding="utf-8")

    assert wikilink.cmd_tag(vault, "#mimic") == 0
    assert capsys.readouterr().out.split() == ["journal/bloc.md", "journal/inline.md"]
    assert wikilink.cmd_tag(vault, "mimic/hosp") == 0
    assert capsys.readouterr().out.split() == ["journal/inline.md"]
    assert wikilink.cmd_tag(vault, "autre") == 0
    assert capsys.readouterr().out.split() == ["journal/bloc.md"]
