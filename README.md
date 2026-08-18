# ml-project-template

Gabarit **copier** d'un projet de machine learning tel qu'AFIB-Predict l'a stabilisé : reproductible par **pixi**, piloté par **spec-kit**, exécuté par **Claude Code**, documenté dans un vault **Obsidian** (`docs/`) que des scripts tiennent en ordre (Markdown déplié, wikilinks audités, cartes et index complétés seuls), avec l'observabilité des traitements longs livrée dès le premier jour.

## Utiliser

```bash
copier copy gh:remicastaing/ml-project-template mon-projet   # ou le chemin local du clone
cd mon-projet && cp .env.example .env && pixi install && pixi run test
git init && git add -A && git commit -m "chore: projet instancié depuis ml-project-template"
uv tool install specify-cli --from git+https://github.com/github/spec-kit.git && specify init . --ai claude
```

Puis dans Claude Code : `/speckit.constitution` en collant `.claude/constitution-seed.md`, et l'installation du plugin de skills (`/plugin marketplace add remicastaing/project-kit` puis `/plugin install vaultkit@project-kit`).

Quand le gabarit évolue : `copier update` dans le projet repropage les changements (les réponses sont dans `.copier-answers.yml`).

## Ce que contient un projet instancié

| Pièce | Rôle |
|---|---|
| `CLAUDE.md` + `.claude/CLAUDE-gestion.md` | le contrat avec Claude Code : couche générique importée (mise à jour par `copier update`) + couche projet à compléter (`TODO`) |
| `.claude/settings.json` | trois hooks PostToolUse : `md_unwrap`, `wikilink`, `vault_index` |
| `.claude/constitution-seed.md` | dix principes d'ingénierie à coller dans `/speckit.constitution` |
| `pixi.toml` | env + tâches `nb`, `test`, `progress`, `md-unwrap`, `wikilink`, `vault`, `vault-index` |
| `src/<pkg>/runstate.py`, `completion.py` | avancement persistant des runs longs ; marqueur `done.json` d'idempotence — avec leurs tests |
| `scripts/` | `md_unwrap.py`, `wikilink.py`, `vault_index.py` et leurs hooks — avec leurs tests |
| `docs/` | `index.md` court, `templates/`, cartes `_MOC.md` semées, `.vault-index.toml`, `.wikilex.toml`, `reference/planification.md`, `backlog/backlog.md` |
| `.gitignore`, `.env.example`, `pytest.ini` | gouvernance des données hors dépôt |

Le pourquoi de chaque pièce : [docs/retex-afib-predict.md](docs/retex-afib-predict.md) (retex du projet d'origine et tutoriel manuel dont ce gabarit est l'automatisation).

## Développer le gabarit

Le contenu instancié est sous `template/` ; les fichiers `.jinja` sont rendus, les autres copiés tels quels. Tester une modification :

```bash
copier copy --defaults --data project_name=demo --data package_name=demo --trust . /tmp/demo && (cd /tmp/demo && pixi install && pixi run test)
```
