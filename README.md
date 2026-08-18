# ml-project-template

Gabarit **copier** d'un projet de machine learning tel qu'AFIB-Predict l'a stabilisé : reproductible par **pixi**, piloté par **spec-kit**, exécuté par **Claude Code**, documenté dans un vault **Obsidian** (`docs/`) que des scripts tiennent en ordre (Markdown déplié, wikilinks audités, cartes et index complétés seuls), avec l'observabilité des traitements longs livrée dès le premier jour.

## Utiliser

```bash
copier copy --trust gh:remicastaing/ml-project-template mon-projet   # ou le chemin local du clone
```

`--trust` autorise les tâches de mise en place, exécutées dans le projet à la création : `git init`, `.env` depuis `.env.example`, `pixi install`, `specify init` (spec-kit, tolérant si `uv` ou le réseau manquent), constitution installée dans `.specify/memory/constitution.md`, premier commit. Il reste à vérifier `DATA_ROOT` dans `.env` et, une fois par machine, à installer le plugin de skills (`/plugin marketplace add remicastaing/project-kit` puis `/plugin install vaultkit@project-kit`).

Quand le gabarit évolue : `copier update --trust` dans le projet repropage les changements (les tâches ne rejouent pas à l'update ; les réponses sont dans `.copier-answers.yml`).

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
copier copy --trust --defaults --vcs-ref HEAD --data project_name=demo --data package_name=demo . /tmp/demo && (cd /tmp/demo && pixi run test)   # --vcs-ref HEAD : sinon copier prend le dernier tag
```
