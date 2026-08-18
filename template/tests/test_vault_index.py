"""Tests du compléteur de cartes (scripts/vault_index.py).

Chaque test construit un mini-vault jetable (une carte rédigée à la main, quelques notes) et
vérifie ce que le script insère — et surtout ce qu'il ne touche pas.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "vault_index.py"
_spec = importlib.util.spec_from_file_location("vault_index", SCRIPT)
vault_index = importlib.util.module_from_spec(_spec)
sys.modules["vault_index"] = vault_index  # requis par @dataclass avec `from __future__ import annotations`
_spec.loader.exec_module(vault_index)

CONFIG = """
[[carte]]
notes = "concepts/*.md"
carte = "concepts/_MOC.md"
section = "À classer"
ordre = "nom"

[[carte]]
notes = "decisions/*.md"
carte = "index.md"
section = "Décisions (ADR)"
ordre = "nom"

[[carte]]
notes = "lectures/*.md"
carte = "lectures/_MOC.md"
section = "Fiches"
ordre = "fin"

[[carte]]
notes = "cours/*/index.md"
carte = "cours/_MOC.md"
section = "Cours disponibles"
ordre = "fin"
lien = "chemin"
"""

MOC_CONCEPTS = """---
tags: [moc]
---
# Carte des concepts

## Analyse de survie
- [[Censure]]
- [[Risques concurrents]] ← décès

## Cohorte
- [[ECG index]]
"""

INDEX = """# Index

## Décisions (ADR)
- [[0001-premier]]
- [[0003-troisieme]] *(renuméroté)*

## Journal
- [[journal/_MOC]]
"""


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    (tmp_path / ".vault-index.toml").write_text(CONFIG, encoding="utf-8")
    concepts = tmp_path / "concepts"
    concepts.mkdir()
    (concepts / "_MOC.md").write_text(MOC_CONCEPTS, encoding="utf-8")
    for name in ("Censure", "Risques concurrents", "ECG index"):
        (concepts / f"{name}.md").write_text(f"# {name}\n", encoding="utf-8")
    decisions = tmp_path / "decisions"
    decisions.mkdir()
    (decisions / "0001-premier.md").write_text("# 0001 — Premier\n", encoding="utf-8")
    (decisions / "0003-troisieme.md").write_text("# 0003 — Troisième\n", encoding="utf-8")
    (tmp_path / "index.md").write_text(INDEX, encoding="utf-8")
    (tmp_path / "lectures").mkdir()
    (tmp_path / "lectures" / "_MOC.md").write_text("# Lectures\n\n## Fiches\n- [[a-2020]] — résumé A\n", encoding="utf-8")
    (tmp_path / "lectures" / "a-2020.md").write_text("# Titre A\n", encoding="utf-8")
    (tmp_path / "cours").mkdir()
    (tmp_path / "cours" / "_MOC.md").write_text("# Cours\n\n## Cours disponibles\n\n## Cours envisagés\n- rien\n", encoding="utf-8")
    return tmp_path


def run(vault: Path, mode: str = "write") -> int:
    return vault_index.run(vault, vault / ".vault-index.toml", mode)


def test_un_vault_a_jour_ne_change_rien(vault: Path):
    before = {p: p.read_text(encoding="utf-8") for p in vault.rglob("*.md")}
    assert run(vault) == 0
    assert {p: p.read_text(encoding="utf-8") for p in vault.rglob("*.md")} == before
    assert run(vault, "check") == 0


def test_un_concept_sans_theme_va_dans_la_section_d_accueil(vault: Path):
    (vault / "concepts" / "Calibration.md").write_text("# Calibration\n", encoding="utf-8")
    run(vault)
    text = (vault / "concepts" / "_MOC.md").read_text(encoding="utf-8")
    assert text.endswith("## À classer\n- [[Calibration]]\n")
    assert "- [[Risques concurrents]] ← décès" in text  # rien d'existant n'a bougé


def test_le_theme_du_front_matter_designe_la_section(vault: Path):
    (vault / "concepts" / "Pondération IPCW.md").write_text(
        "---\ntheme: Analyse de survie\nsummary: corrige la censure\n---\n# Pondération IPCW\n", encoding="utf-8"
    )
    run(vault)
    text = (vault / "concepts" / "_MOC.md").read_text(encoding="utf-8")
    assert "- [[ECG index]]\n" in text
    section = text.split("## Analyse de survie")[1].split("## Cohorte")[0]
    assert "- [[Pondération IPCW]] — corrige la censure" in section
    assert "## À classer" not in text


def test_un_theme_inconnu_retombe_sur_la_section_d_accueil(vault: Path):
    (vault / "concepts" / "X.md").write_text("---\ntheme: Nulle part\n---\n# X\n", encoding="utf-8")
    run(vault)
    text = (vault / "concepts" / "_MOC.md").read_text(encoding="utf-8")
    assert "## Nulle part" not in text
    assert "## À classer\n- [[X]]" in text


def test_les_adr_s_inserent_tries_avec_leur_titre_sans_le_numero(vault: Path):
    (vault / "decisions" / "0002-deuxieme.md").write_text("# 0002 — Le deuxième choix\n", encoding="utf-8")
    (vault / "decisions" / "0004-quatrieme.md").write_text("# 0004 — Quatrième\n", encoding="utf-8")
    run(vault)
    lines = (vault / "index.md").read_text(encoding="utf-8").splitlines()
    section = lines[lines.index("## Décisions (ADR)") + 1 : lines.index("## Journal")]
    assert section == [
        "- [[0001-premier]]",
        "- [[0002-deuxieme]] — Le deuxième choix",
        "- [[0003-troisieme]] *(renuméroté)*",
        "- [[0004-quatrieme]] — Quatrième",
        "",
    ]


def test_une_note_citee_ailleurs_dans_la_carte_n_est_pas_dupliquee(vault: Path):
    moc = vault / "concepts" / "_MOC.md"
    moc.write_text(moc.read_text(encoding="utf-8") + "\nVoir aussi [[Calibration|la calibration]].\n", encoding="utf-8")
    (vault / "concepts" / "Calibration.md").write_text("# Calibration\n", encoding="utf-8")
    assert run(vault, "check") == 0
    assert "## À classer" not in moc.read_text(encoding="utf-8")


def test_ordre_fin_ajoute_apres_le_dernier_item(vault: Path):
    (vault / "lectures" / "b-2021.md").write_text("# Titre B\n", encoding="utf-8")
    run(vault)
    assert (vault / "lectures" / "_MOC.md").read_text(encoding="utf-8").endswith(
        "## Fiches\n- [[a-2020]] — résumé A\n- [[b-2021]] — Titre B\n"
    )


def test_lien_par_chemin_pour_les_notes_homonymes(vault: Path):
    course = vault / "cours" / "temps-discret"
    course.mkdir()
    (course / "index.md").write_text("---\nsummary: pourquoi le temps discret\n---\n# Survie en temps discret\n", encoding="utf-8")
    run(vault)
    text = (vault / "cours" / "_MOC.md").read_text(encoding="utf-8")
    assert "## Cours disponibles\n\n- [[cours/temps-discret/index|Survie en temps discret]] — pourquoi le temps discret\n\n## Cours envisagés" in text


def test_check_signale_sans_ecrire(vault: Path):
    (vault / "concepts" / "Calibration.md").write_text("# Calibration\n", encoding="utf-8")
    before = (vault / "concepts" / "_MOC.md").read_text(encoding="utf-8")
    assert run(vault, "check") == 1
    assert (vault / "concepts" / "_MOC.md").read_text(encoding="utf-8") == before


def test_idempotent(vault: Path):
    (vault / "concepts" / "Calibration.md").write_text("# Calibration\n", encoding="utf-8")
    run(vault)
    once = (vault / "concepts" / "_MOC.md").read_text(encoding="utf-8")
    run(vault)
    assert (vault / "concepts" / "_MOC.md").read_text(encoding="utf-8") == once


def test_les_noms_nfd_du_systeme_de_fichiers_sont_reconnus(vault: Path):
    import unicodedata

    name_nfd = unicodedata.normalize("NFD", "Période de blanking")
    (vault / "concepts" / f"{name_nfd}.md").write_text("# Période de blanking\n", encoding="utf-8")
    moc = vault / "concepts" / "_MOC.md"
    moc.write_text(moc.read_text(encoding="utf-8").replace("- [[ECG index]]", "- [[ECG index]]\n- [[Période de blanking]]"), encoding="utf-8")
    assert run(vault, "check") == 0
